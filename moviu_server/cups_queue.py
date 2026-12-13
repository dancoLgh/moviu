"""Linux print monitor, confined to the local CUPS scheduler."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
from ctypes import c_char_p, c_int, c_long, c_void_p
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import sys

from .print_queue import JobState, QueueError, QueueJob, QueueSnapshot, Service


# Public libcups 2.x ABI from cups/cups.h. A desktop using only TCP printers
# should not need CUPS installed, a Python extension, or a C compiler.
class _Job(ct.Structure):
    _fields_ = [
        ("id", c_int), ("dest", c_char_p), ("title", c_char_p), ("user", c_char_p),
        ("format", c_char_p), ("state", c_int), ("size", c_int), ("priority", c_int),
        ("completed_time", c_long), ("creation_time", c_long), ("processing_time", c_long),
    ]


class _Dest(ct.Structure):
    _fields_ = [
        ("name", c_char_p), ("instance", c_char_p), ("is_default", c_int),
        ("num_options", c_int), ("options", c_void_p),
    ]


@ct.CFUNCTYPE(c_void_p, c_char_p, c_void_p, c_char_p, c_char_p, c_void_p)
def _no_prompt(*args):
    # Never let a background poll block on a terminal password prompt.
    return None


@lru_cache(maxsize=1)
def _load_cups():
    library = "libcups.so.2"
    api = ct.CDLL(library)

    def signature(name, result, *args):
        func = getattr(api, name)
        func.restype = result
        func.argtypes = args

    signature("httpConnect2", c_void_p, c_char_p, c_int, c_void_p, c_int, c_int, c_int, c_int, c_void_p)
    signature("httpSetTimeout", None, c_void_p, ct.c_double, c_void_p, c_void_p)
    signature("httpClose", None, c_void_p)
    signature("cupsSetPasswordCB2", None, c_void_p, c_void_p)
    signature("cupsLastError", c_int)
    signature("cupsGetDests2", c_int, c_void_p, ct.POINTER(ct.POINTER(_Dest)))
    signature("cupsFreeDests", None, c_int, ct.POINTER(_Dest))
    signature("cupsGetOption", c_char_p, c_char_p, c_int, c_void_p)
    signature("cupsGetJobs2", c_int, c_void_p, ct.POINTER(ct.POINTER(_Job)), c_char_p, c_int, c_int)
    signature("cupsFreeJobs", None, c_int, ct.POINTER(_Job))
    signature("cupsCancelJob2", c_int, c_void_p, c_char_p, c_int, c_int)
    return api


def _restart_command() -> list[str]:
    if Path("/run/systemd/system").is_dir() and any(
        (Path(path) / "cups.service").exists()
        for path in ("/etc/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system")
    ):
        # systemd asks the active desktop's polkit agent for authorization.
        return ["/usr/bin/systemctl", "restart", "cups.service"]
    if all(Path(path).is_file() for path in ("/etc/init.d/cups", "/usr/sbin/service", "/usr/bin/pkexec")):
        return ["/usr/bin/pkexec", "/usr/sbin/service", "cups", "restart"]
    return []


def _text(value: bytes | None) -> str:
    return (value or b"").decode("utf-8", "replace")


def _printer_problem(state: bytes | None, reasons: bytes) -> str:
    if b"media-empty" in reasons or b"media-needed" in reasons:
        return "Sin papel"
    if b"offline" in reasons or b"connecting-to-device" in reasons:
        return "Sin conexión"
    if b"media-jam" in reasons:
        return "Papel atascado"
    if state == b"5" or b"paused" in reasons:
        return "Impresora en pausa"
    if b"-error" in reasons:
        return "Revisar impresora"
    return ""


def _job_state(state: int, printer_problem: str) -> JobState:
    # IPP pending-held is also used for deliberate holds. A stopped printer
    # is not proof of a bad document, even for processing-stopped jobs.
    if state == 6:
        return JobState.ATTENTION if printer_problem else JobState.ERROR
    return {3: JobState.WAITING, 4: JobState.HELD, 5: JobState.PRINTING}[state]


_PERMISSION_ERRORS = {0x0401, 0x0402, 0x0403, 0x1000}
_NOT_FOUND = 0x0406


def _check_status(status: int) -> None:
    if status in _PERMISSION_ERRORS:
        raise QueueError("CUPS denegó el acceso. Pide permiso al administrador de impresión.")
    if status >= 0x100 and status != _NOT_FOUND:
        raise QueueError("CUPS no pudo consultar la cola de impresión.")


def _read_queues(api, connection, can_restart: bool) -> QueueSnapshot:
    destinations = ct.POINTER(_Dest)()
    count = api.cupsGetDests2(connection, ct.byref(destinations))
    printers = set()
    problems = {}
    try:
        if count <= 0:
            _check_status(api.cupsLastError())
        for i in range(count):
            dest = destinations[i]
            name = _text(dest.name)
            if dest.instance or not name:
                continue
            printers.add(name)
            state = api.cupsGetOption(b"printer-state", dest.num_options, dest.options)
            reasons = api.cupsGetOption(b"printer-state-reasons", dest.num_options, dest.options)
            problem = _printer_problem(state, reasons or b"")
            if problem:
                problems[name] = problem
    finally:
        api.cupsFreeDests(max(0, count), destinations)

    items = ct.POINTER(_Job)()
    count = api.cupsGetJobs2(connection, ct.byref(items), None, 0, 0)  # All users, active jobs.
    jobs = []
    try:
        if count <= 0:
            _check_status(api.cupsLastError())
        for i in range(count):
            job = items[i]
            if not 3 <= job.state <= 6 or not job.dest or job.id <= 0:
                continue
            name = _text(job.dest)
            printers.add(name)
            jobs.append(QueueJob(
                name, job.id, _text(job.title), _text(job.user), str(job.creation_time),
                _job_state(job.state, problems.get(name, "")),
            ))
    finally:
        api.cupsFreeJobs(max(0, count), items)
    return QueueSnapshot(Service.RUNNING, tuple(sorted(printers, key=str.casefold)), tuple(jobs),
                         problems, can_restart)


class CupsQueue:
    system = "CUPS"

    def __init__(self, socket_path: str | None = None) -> None:
        self._socket_path = socket_path

    @contextmanager
    def _connection(self):
        try:
            api = _load_cups()
        except (OSError, AttributeError) as exc:
            raise QueueError("Instala CUPS y su biblioteca para gestionar las impresoras locales.") from exc
        # Do not follow a remote CUPS_SERVER or a per-user client.conf.
        address = self._socket_path or next(
            (path for path in ("/run/cups/cups.sock", "/var/run/cups/cups.sock") if Path(path).is_socket()),
            "127.0.0.1",
        )
        api.cupsSetPasswordCB2(_no_prompt, None)
        conn = api.httpConnect2(os.fsencode(address), 631, None, 0, 0, 1, 1500, None)
        if not conn:
            raise ConnectionError
        try:
            api.httpSetTimeout(conn, 3.0, None, None)
            yield api, conn
        finally:
            api.httpClose(conn)

    def read(self) -> QueueSnapshot:
        can_restart = self._socket_path is None and bool(_restart_command())
        try:
            with self._connection() as (api, conn):
                return _read_queues(api, conn, can_restart)
        except ConnectionError:
            if can_restart:
                return QueueSnapshot(Service.STOPPED, can_restart=True, detail="No se pudo conectar con CUPS.")
            return QueueSnapshot(Service.UNAVAILABLE, detail="No hay un servidor CUPS local disponible.")
        except QueueError as exc:
            return QueueSnapshot(Service.UNAVAILABLE, can_restart=can_restart, detail=str(exc))

    def cancel(self, jobs: tuple[QueueJob, ...], errors_only: bool) -> None:
        try:
            with self._connection() as (api, conn):
                current = _read_queues(api, conn, False)
                confirmed = set(jobs)
                failed = set()
                for job in current.jobs:
                    if job in confirmed and job.eligible(errors_only):
                        status = api.cupsCancelJob2(conn, job.printer.encode(), job.number, 0)
                        if status >= 0x100 and status != _NOT_FOUND:
                            failed.add(status)
                if failed.intersection(_PERMISSION_ERRORS):
                    raise QueueError("Faltan permisos para eliminar algunos trabajos de CUPS.")
                if failed:
                    raise QueueError("CUPS no pudo eliminar algunos trabajos.")
        except ConnectionError as exc:
            raise QueueError("No se pudo conectar con CUPS para eliminar los trabajos.") from exc

    def restart(self) -> None:
        command = _restart_command() if self._socket_path is None else []
        if not command:
            raise QueueError("No se puede reiniciar CUPS en este equipo.")
        env = os.environ.copy()
        if getattr(sys, "frozen", False):
            env["LD_LIBRARY_PATH"] = env.get("LD_LIBRARY_PATH_ORIG", "")
        try:
            subprocess.run(command, check=True, timeout=90, env=env, stdin=subprocess.DEVNULL, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise QueueError("No se pudo reiniciar CUPS. Comprueba los permisos de administrador.") from exc
