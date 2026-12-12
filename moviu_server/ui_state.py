"""Display-independent state used by the desktop interface."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from threading import Lock


NO_API_KEY_WARNING = (
    "Sin API key, cualquier aplicación o equipo con acceso a Moviu puede imprimir. "
    "Se recomienda usar esta opción solo en redes privadas, controladas y seguras."
)


NAV_ITEMS = (
    ("home", "Inicio"),
    ("activity", "Actividad"),
    ("printers", "Impresoras"),
    ("connection", "Conexión"),
    ("settings", "Configuración"),
    ("help", "Ayuda"),
)


def moviu_connection_addresses(host: str, port: int, local_ip: str) -> tuple[str, str]:
    """Return a client address, without URL scheme, with and without a port."""
    address = local_ip if host in {"0.0.0.0", "::"} else host
    if address == "localhost":
        address = "127.0.0.1"
    endpoint = f"[{address}]:{port}" if ":" in address else f"{address}:{port}"
    return address, endpoint


def certificate_portal_url(api_host: str, portal_port: int, local_ip: str) -> str:
    """Return the client-facing URL for the HTTP certificate portal."""

    display_host = local_ip if api_host == "0.0.0.0" else api_host
    return f"http://{display_host}:{portal_port}/certificado"


def printer_width_label(pixels: int) -> str:
    """Known paper widths share the same label in the selector and the overview."""
    return {576: "576 px (80 mm)", 384: "384 px (58 mm)"}.get(pixels, f"{pixels} px")


def printer_route_label(
    printer_host: str,
    printer_port: int,
    bridge_enabled: bool,
    bridge_port: int,
) -> str:
    """Describe whether the default printer points to the local USB bridge."""

    is_local = printer_host.strip().lower() in {"127.0.0.1", "localhost"}
    if is_local and printer_port == bridge_port:
        return "Puente USB local" if bridge_enabled else "Ruta local; habilita el puente USB"
    return "Impresora de red"


def tooltip_coordinates(
    anchor_x: int,
    anchor_y: int,
    anchor_width: int,
    tooltip_width: int,
    tooltip_height: int,
    screen_width: int,
    screen_height: int,
    margin: int = 8,
) -> tuple[int, int]:
    """Position a tooltip beside its anchor while keeping it on-screen."""

    x = anchor_x + anchor_width + margin
    if x + tooltip_width + margin > screen_width:
        x = anchor_x - tooltip_width - margin
    x = max(margin, min(x, screen_width - tooltip_width - margin))
    y = max(margin, min(anchor_y, screen_height - tooltip_height - margin))
    return x, y


@dataclass(frozen=True)
class ActivityEvent:
    level: str
    message: str
    created_at: float

    @property
    def time_label(self) -> str:
        return datetime.fromtimestamp(self.created_at).strftime("%H:%M:%S")


class ActivityFeed:
    """Keep a bounded, thread-safe collection of application log events."""

    def __init__(self, max_events: int = 100) -> None:
        if max_events <= 0:
            raise ValueError("max_events must be greater than zero")
        self._events: deque[ActivityEvent] = deque(maxlen=max_events)
        self._lock = Lock()

    def add(self, level: str, message: str, created_at: float) -> None:
        event = ActivityEvent(level=level, message=message, created_at=created_at)
        with self._lock:
            self._events.append(event)

    def recent(self, limit: int = 4) -> tuple[ActivityEvent, ...]:
        if limit <= 0:
            return ()
        with self._lock:
            return tuple(list(self._events)[-limit:][::-1])
