"""Local print queues. Only the desktop can request maintenance."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import sys
from typing import Protocol


class QueueError(RuntimeError):
    """An explanation safe to show in the desktop, without document details."""


class JobState(Enum):
    WAITING = "En espera"
    PRINTING = "Imprimiendo"
    PAUSED = "En pausa"
    HELD = "Retenido"
    PAPER = "Sin papel"
    OFFLINE = "Sin conexión"
    ATTENTION = "Revisar impresora"
    DELETING = "Eliminando"
    ERROR = "Con error"


@dataclass(frozen=True)
class QueueJob:
    printer: str
    number: int
    title: str = field(repr=False)
    owner: str = field(repr=False)
    submitted: str
    # A change of state does not make this a different job.
    state: JobState = field(compare=False)

    def eligible(self, errors_only: bool) -> bool:
        return self.state == JobState.ERROR if errors_only else self.state != JobState.DELETING


class Service(Enum):
    RUNNING = "En funcionamiento"
    STOPPED = "Servicio detenido"
    UNAVAILABLE = "No disponible"
    UNREACHABLE = "Sin respuesta"


class Action(Enum):
    ERRORS = "Eliminar con error"
    CLEAR = "Vaciar cola"
    RESTART = "Reiniciar servicio"
    REPAIR = "Limpiar y reiniciar"

    @property
    def restarts(self) -> bool:
        return self in (Action.REPAIR, Action.RESTART)


@dataclass(frozen=True)
class QueueSnapshot:
    service: Service
    printers: tuple[str, ...] = ()
    jobs: tuple[QueueJob, ...] = ()
    # Only printers with a problem have an entry here.
    problems: dict[str, str] = field(default_factory=dict)
    can_restart: bool = False
    detail: str = ""

    def visible(self, printer: str | None) -> tuple[QueueJob, ...]:
        return tuple(job for job in self.jobs if printer is None or job.printer == printer)

    def targets(self, action: Action, printer: str | None) -> tuple[QueueJob, ...]:
        if action == Action.RESTART or self.service != Service.RUNNING:
            return ()
        if action == Action.REPAIR:
            # A stalled "Deleting" job can itself be the reason to restart.
            # Adapters skip already-pending deletions. Verify them afterwards.
            return self.visible(printer)
        return tuple(job for job in self.visible(printer) if job.eligible(action == Action.ERRORS))

    def allows(self, action: Action, printer: str | None) -> bool:
        if action.restarts and not self.can_restart:
            return False
        return action == Action.RESTART or bool(self.targets(action, printer))

    def summary(self, printer: str | None = None, *, show_problem: bool = True) -> str:
        if self.service != Service.RUNNING:
            return self.service.value
        jobs = self.visible(printer)
        errors = sum(job.state == JobState.ERROR for job in jobs)
        if errors:
            return f"{len(jobs)} en cola · {errors} con error"
        problems = [msg for name, msg in self.problems.items() if printer in (None, name)]
        if problems and show_problem:
            return problems[0] if len(problems) == 1 else f"{len(problems)} impresoras para revisar"
        if not self.printers:
            return "Sin impresoras instaladas"
        if not jobs:
            return "Sin trabajos pendientes"
        return "1 trabajo en cola" if len(jobs) == 1 else f"{len(jobs)} trabajos en cola"

    def confirmation(self, action: Action, printer: str | None, system: str) -> str:
        parts = []
        if action != Action.RESTART:
            count = len(self.targets(action, printer))
            scope = f"«{printer}»" if printer else "todas las impresoras"
            jobs = "1 trabajo" if count == 1 else f"{count} trabajos"
            if action == Action.ERRORS:
                jobs += " con error"
            text = f"Vas a eliminar {jobs} de {scope}."
            if action == Action.ERRORS:
                text += " Los demás se conservarán."
            else:
                text += " Puede haber documentos de otras personas."
            parts.append(f"{text} Esta acción no se puede deshacer.")
        if action.restarts:
            verb = "iniciar" if self.service == Service.STOPPED else "reiniciar"
            scope = " para todas las impresoras" if printer or action == Action.RESTART else ""
            parts.append(f"Se va a {verb} el servicio de impresión de {system}{scope}. "
                         "El sistema puede pedir permiso de administrador.")
        return "\n\n".join(parts)


class QueueBackend(Protocol):
    system: str

    def read(self) -> QueueSnapshot: ...

    def cancel(self, jobs: tuple[QueueJob, ...], errors_only: bool) -> None:
        """Recheck job identities and eligibility before cancelling."""
        ...

    def restart(self) -> None: ...


def local_backend() -> QueueBackend:
    if sys.platform == "win32":
        from .windows_queue import WindowsQueue

        return WindowsQueue()
    from .cups_queue import CupsQueue

    return CupsQueue()


@dataclass(frozen=True)
class MaintenanceResult:
    snapshot: QueueSnapshot
    message: str
    warning: bool


def maintain(
    backend: QueueBackend,
    before: QueueSnapshot,
    action: Action,
    printer: str | None,
) -> MaintenanceResult:
    """Use the confirmed selection, never a blanket purge of the live queue."""
    if not before.allows(action, printer):
        raise QueueError("La acción ya no está disponible. Actualiza la cola.")
    targets = before.targets(action, printer)
    warnings = []
    completed = []
    to_cancel = tuple(job for job in targets if job.state != JobState.DELETING)
    if to_cancel:
        try:
            backend.cancel(to_cancel, action == Action.ERRORS)
        except QueueError as exc:
            warnings.append(str(exc))
    if action.restarts:
        try:
            backend.restart()
        except QueueError as exc:
            warnings.append(str(exc))
        else:
            completed.append("Servicio iniciado." if before.service == Service.STOPPED else "Servicio reiniciado.")

    after = backend.read()
    if after.service != Service.RUNNING or after.detail:
        warnings.append("No se pudo verificar el estado de la cola.")
    elif targets:
        confirmed = set(targets)
        remaining = [job for job in after.jobs if job in confirmed]
        if any(job.printer not in after.printers for job in targets):
            warnings.append("Ya no se puede comprobar una de las impresoras.")
        elif remaining and action == Action.ERRORS and all(job.state != JobState.ERROR for job in remaining):
            completed.insert(0, "Se conservaron los trabajos que dejaron de tener error.")
        elif remaining and not warnings:
            warnings.append("Aún quedan trabajos en cola. Revisa su estado antes de volver a imprimir.")
        elif not remaining:
            completed.insert(0, "Los trabajos elegidos ya no están en cola.")
    return MaintenanceResult(after, " ".join(completed + warnings), bool(warnings))
