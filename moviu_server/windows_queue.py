"""Read and maintain local Windows queues without blocking the desktop."""

from __future__ import annotations

from contextlib import closing, contextmanager
import ctypes
from itertools import groupby
from multiprocessing import get_context
from pathlib import Path
import subprocess
import sys

from .print_queue import JobState, QueueError, QueueJob, QueueSnapshot, Service

if sys.platform == "win32":
    from pywintypes import error as Win32Error
    import win32api
    import win32print
    import win32service
else:
    # Pure status parsing and the spooler adapter can be tested on Linux.
    Win32Error = OSError


def _printer_problem(status: int) -> str:
    # PRINTER_STATUS_* in WinSpool.h
    for mask, text in (
        (0x0008, "Papel atascado"),
        (0x0010, "Sin papel"),
        (0x0080 | 0x1000, "Sin conexión"),
        (0x0001, "Impresora en pausa"),
        (0x0002 | 0x0040 | 0x100000, "Revisar impresora"),
    ):
        if status & mask:
            return text
    return ""


def _job(printer: str, info: dict) -> QueueJob | None:
    # JOB_STATUS_* can be combined. A recoverable condition takes priority
    # over a generic ERROR bit so that errors-only cleanup is conservative.
    flags = info["Status"]
    if flags & (0x0080 | 0x0100 | 0x1000):  # PRINTED, DELETED, COMPLETE
        return None
    state = JobState.WAITING
    for mask, value in (
        (0x0004, JobState.DELETING),
        (0x0040, JobState.PAPER),
        (0x0020, JobState.OFFLINE),
        (0x0001, JobState.PAUSED),
        (0x0400, JobState.ATTENTION),
        (0x0002, JobState.ERROR),
        (0x0200, JobState.ATTENTION),
        (0x0010, JobState.PRINTING),
    ):
        if flags & mask:
            state = value
            break
    return QueueJob(printer, info["JobId"], info["pDocument"] or "", info["pUserName"] or "",
                    str(info["Submitted"]), state)


def _service_stopped() -> bool:
    manager = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
    try:
        handle = win32service.OpenService(manager, "Spooler", win32service.SERVICE_QUERY_STATUS)
        try:
            return win32service.QueryServiceStatus(handle)[1] == win32service.SERVICE_STOPPED
        finally:
            win32service.CloseServiceHandle(handle)
    finally:
        win32service.CloseServiceHandle(manager)


@contextmanager
def _printer(name: str):
    handle = win32print.OpenPrinter(name)
    try:
        yield handle
    finally:
        win32print.ClosePrinter(handle)


def _read() -> QueueSnapshot:
    try:
        if _service_stopped():
            return QueueSnapshot(Service.STOPPED, can_restart=True)
    except Win32Error:
        # Some accounts can read the queues but not query the service manager.
        pass
    printers = sorted({
        item["pPrinterName"] for item in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL, None, 4)
        if item["pPrinterName"] and not item["pPrinterName"].startswith("\\\\")
    }, key=str.casefold)
    jobs = {}
    problems = {}
    incomplete = False
    for name in printers:
        try:
            with _printer(name) as handle:
                problem = _printer_problem(win32print.GetPrinter(handle, 6)["Status"])
                if problem:
                    problems[name] = problem
                offset = 0
                while True:
                    batch = win32print.EnumJobs(handle, offset, 256, 1)
                    for item in batch:
                        job = _job(name, item)
                        if job:
                            jobs[name, job.number] = job
                    if len(batch) < 256:
                        break
                    offset += len(batch)
        except Win32Error as exc:
            incomplete = True
            problems[name] = "Sin permiso para ver la cola" if exc.winerror == 5 else "No se pudo leer la cola"
    return QueueSnapshot(Service.RUNNING, tuple(printers), tuple(jobs.values()), problems, can_restart=True,
                         detail="Algunas colas no se pudieron consultar." if incomplete else "")


def _cancel(jobs: tuple[QueueJob, ...], errors_only: bool) -> None:
    failures = set()
    for name, group in groupby(jobs, key=lambda job: job.printer):
        try:
            with _printer(name) as handle:
                for job in group:
                    try:
                        current = _job(name, win32print.GetJob(handle, job.number, 1))
                        if current == job and current.eligible(errors_only):
                            win32print.SetJob(handle, job.number, 0, None, win32print.JOB_CONTROL_DELETE)
                    except Win32Error as exc:
                        if exc.winerror not in (2, 87):  # Finished between reads.
                            failures.add(exc.winerror)
        except Win32Error as exc:
            failures.add(exc.winerror)
    if 5 in failures:
        raise QueueError("Faltan permisos para eliminar algunos trabajos. Consulta al administrador.")
    if failures:
        raise QueueError("Windows no pudo eliminar algunos trabajos.")


def _worker(pipe, jobs, errors_only):
    with pipe:
        try:
            pipe.send(_read() if jobs is None else _cancel(jobs, errors_only))
        except QueueError as exc:
            pipe.send(exc)
        except Exception:
            pipe.send(QueueError("Windows no pudo acceder a la cola de impresión."))


def _spooler_call(jobs=None, errors_only=False):
    # Some Winspool calls keep Python's interpreter lock while waiting on
    # an unresponsive spooler. Bound them in a disposable helper process.
    context = get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    worker = context.Process(target=_worker, args=(send, jobs, errors_only), daemon=True)
    with receive, send, closing(worker) as child:
        child.start()
        send.close()
        try:
            if not receive.poll(10 if jobs is None else 30):
                raise QueueError("La cola de Windows no responde. Prueba a reiniciar el servicio.")
            result = receive.recv()
            if isinstance(result, QueueError):
                raise result
            return result
        finally:
            child.join(0.3)
            if child.is_alive():
                child.terminate()
                child.join()


class WindowsQueue:
    system = "Windows"

    def read(self) -> QueueSnapshot:
        try:
            return _spooler_call()
        except (OSError, EOFError, QueueError):
            return QueueSnapshot(Service.UNREACHABLE, can_restart=True,
                                 detail="La cola de Windows no responde. Prueba a reiniciar el servicio.")

    def cancel(self, jobs: tuple[QueueJob, ...], errors_only: bool) -> None:
        try:
            _spooler_call(jobs, errors_only)
        except (OSError, EOFError) as exc:
            raise QueueError("No se pudo completar la limpieza de la cola.") from exc

    def restart(self) -> None:
        # Elevate only this fixed operation. No printer, job or document name
        # ever enters the command line or the privileged process.
        program = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
        script = "Restart-Service -Name Spooler -ErrorAction Stop"
        if not ctypes.windll.shell32.IsUserAnAdmin():
            script = (
                "$ErrorActionPreference = 'Stop'; "
                "$p = Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') "
                "-Verb RunAs -Wait -PassThru -WindowStyle Hidden "
                f"-ArgumentList '-NoProfile -NonInteractive -Command {script}'; "
                "exit $p.ExitCode"
            )
        try:
            subprocess.run([str(program), "-NoProfile", "-NonInteractive", "-Command", script],
                           check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=90)
        except (OSError, subprocess.SubprocessError) as exc:
            raise QueueError("No se pudo reiniciar el servicio. Comprueba los permisos de administrador.") from exc
