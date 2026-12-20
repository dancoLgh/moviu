"""Tkinter desktop shell that manages the local API server."""

from __future__ import annotations

from dataclasses import replace
import logging
import os
from queue import Empty, Full, Queue, SimpleQueue
import re
import signal
import subprocess
import socket
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

import pystray
from PIL import Image, ImageTk

import uvicorn

from .appearance import system_is_dark
from .autostart import configure_autostart
from .certs import (
    ca_certificate_path,
    certificate_sha256_fingerprint,
    certificates_folder,
    ensure_certificates,
    export_ca_certificate,
    install_certificate_in_system,
)
from .config import AppConfig, CONFIG_DIR, load_config, save_config, THEMES, VERSION
from .configuration_templates import build_template_config
from .setup_wizard import SetupWizard
from .server import certificate_http_port, create_api, create_certificate_api
from .usb_bridge import UsbBridgeController, discover_printers
from .mdns import MoviuServiceAnnouncer, get_local_ip, get_local_ips
from .network_access import (
    NetworkAccessError,
    close_local_network_ports,
    is_local_network_bind,
    open_local_network_ports,
)
from .logging_config import build_uvicorn_log_config
from .queue_ui import QueueMonitor
from .resources import APP_ICON_ICO_PATH, load_app_icon
from .ui_theme import DesktopTheme, follow_background, style_text
from .ui_state import (
    ActivityFeed,
    NAV_ITEMS,
    NO_API_KEY_WARNING,
    moviu_connection_addresses,
    certificate_portal_url,
    printer_route_label,
    printer_width_label,
    tooltip_coordinates,
)
from .updater import (
    RELEASES_URL,
    WEBSITE_DOWNLOAD_URL,
    UpdateError,
    acknowledge_update_startup,
    download_update,
    get_latest_release_info,
    is_newer_release,
    launch_self_update,
    open_release_page,
    self_update_support,
    verify_staged_update,
)

CHANGELOG_PATH = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def _suppress_windows_connection_reset_noise() -> None:
    """Ignore benign WinError 10054 raised while closing HTTPS connections."""
    if not sys.platform.startswith("win"):
        return

    try:
        from asyncio import proactor_events
    except Exception:
        return

    transport_cls = proactor_events._ProactorBasePipeTransport
    if getattr(transport_cls, "_moviu_connection_reset_patch", False):
        return

    original = transport_cls._call_connection_lost

    def patched_call_connection_lost(self, exc):
        try:
            return original(self, exc)
        except ConnectionResetError as err:
            if getattr(err, "winerror", None) == 10054:
                logging.debug("Conexión HTTPS cerrada por el cliente durante cleanup: %s", err)
                return None
            raise

    transport_cls._call_connection_lost = patched_call_connection_lost
    transport_cls._moviu_connection_reset_patch = True


def _certificate_hosts(config: AppConfig) -> list[str]:
    hosts = ["localhost", "127.0.0.1", *get_local_ips()]
    if config.host not in ("0.0.0.0", "127.0.0.1", "localhost"):
        hosts.append(config.host)
    return hosts


THEME_LABELS = {"system": "Sistema", "light": "Claro", "dark": "Oscuro"}


class HelpTooltip:
    """Small contextual popover shown by a field's help button."""

    def __init__(self, widget: ttk.Button | ttk.Radiobutton, text: str) -> None:
        self.widget = widget
        self.text = text
        self.window: tk.Toplevel | None = None
        self.pinned = False
        if isinstance(widget, ttk.Button):
            widget.configure(command=self.toggle)
        widget.bind("<Enter>", self._show_on_hover, add="+")
        widget.bind("<Leave>", self._hide_after_hover, add="+")

    def _show_on_hover(self, _event: tk.Event) -> None:
        self.show()

    def _hide_after_hover(self, _event: tk.Event) -> None:
        if not self.pinned:
            self.hide()

    def toggle(self) -> None:
        if self.window is not None and self.pinned:
            self.pinned = False
            self.hide()
            return
        self.pinned = True
        self.show()

    def show(self) -> None:
        if self.window is not None:
            return
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        self.window.configure(bg="#2a405b")
        label = tk.Label(
            self.window,
            text=self.text,
            justify=tk.LEFT,
            wraplength=320,
            bg="#102238",
            fg="#dce7f5",
            padx=12,
            pady=9,
            font=("Segoe UI", 9),
        )
        label.pack(padx=1, pady=1)
        self.window.update_idletasks()
        x, y = tooltip_coordinates(
            self.widget.winfo_rootx(),
            self.widget.winfo_rooty(),
            self.widget.winfo_width(),
            self.window.winfo_reqwidth(),
            self.window.winfo_reqheight(),
            self.widget.winfo_screenwidth(),
            self.widget.winfo_screenheight(),
        )
        self.window.wm_geometry(f"+{x}+{y}")

    def hide(self) -> None:
        if self.window is not None:
            self.window.destroy()
            self.window = None


class ServerController:
    """Manage the uvicorn server on a background thread."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.certificate_server: uvicorn.Server | None = None
        self.certificate_thread: threading.Thread | None = None
        self.mdns_announcer: MoviuServiceAnnouncer | None = None

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        _ensure_streams()
        _suppress_windows_connection_reset_noise()
        portal_port = certificate_http_port(self.config.port)
        # Generate certificate for localhost, internal IP and configured host
        cert_hosts = _certificate_hosts(self.config)
            
        cert_path, key_path = ensure_certificates(
            Path(self.config.ssl_cert_path), Path(self.config.ssl_key_path), cert_hosts
        )
        app = create_api(self.config)
        uvicorn_config = uvicorn.Config(
            app,
            host=self.config.bind_host,
            port=self.config.port,
            log_level="info",
            log_config=self._log_config(),
            ssl_certfile=str(cert_path),
            ssl_keyfile=str(key_path),
            proxy_headers=False,
        )
        certificate_config = uvicorn.Config(
            create_certificate_api(self.config),
            host=self.config.bind_host,
            port=portal_port,
            log_level="info",
            log_config=self._log_config(),
        )
        self.server = uvicorn.Server(uvicorn_config)
        self.certificate_server = uvicorn.Server(certificate_config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.certificate_thread = threading.Thread(
            target=self.certificate_server.run,
            daemon=True,
        )
        try:
            self.thread.start()
            self.certificate_thread.start()
        except Exception:
            self.stop()
            raise

    def announce_mdns(self) -> None:
        if not is_local_network_bind(self.config.bind_host):
            return
        if self.mdns_announcer or not self.server or not self.server.started:
            return
        self.mdns_announcer = MoviuServiceAnnouncer(
            port=self.config.port,
            instance_name="Moviu Print Server",
            properties={
                "version": VERSION,
                "api_version": "1.0",
                "protocol": "https",
                "certificate_http_port": certificate_http_port(self.config.port),
            },
        )
        self.mdns_announcer.start()

    def stop(self) -> bool:
        # Stop mDNS announcement
        if self.mdns_announcer:
            self.mdns_announcer.stop()
            self.mdns_announcer = None

        if self.server:
            self.server.should_exit = True
        if self.certificate_server:
            self.certificate_server.should_exit = True
        server_threads = (
            (self.server, self.thread),
            (self.certificate_server, self.certificate_thread),
        )
        for _server, thread in server_threads:
            if thread and thread.is_alive():
                thread.join(timeout=2)
        for server, thread in server_threads:
            if server and thread and thread.is_alive():
                server.force_exit = True
                thread.join(timeout=3)
        if any(thread and thread.is_alive() for _server, thread in server_threads):
            logging.error("Uno de los servicios de Moviu no respondió al apagado")
            return False
        self.server = None
        self.thread = None
        self.certificate_server = None
        self.certificate_thread = None
        return True

    def _log_config(self) -> dict:
        log_file = certificates_folder() / "app.log"
        stream = sys.stdout or sys.__stdout__
        if stream is None:
            stream = open(os.devnull, "w", encoding="utf-8")
        return build_uvicorn_log_config(log_file, stream)


class DesktopViewport(ttk.Frame):
    """Fit the active view to the window, allowing overflow on small displays."""

    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            self, highlightthickness=0, borderwidth=0,
            xscrollincrement=1, yscrollincrement=1,
        )
        follow_background(self.canvas)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.content = ttk.Frame(self.canvas)
        self.canvas.create_window(0, 0, window=self.content, anchor="nw")
        self.canvas.bind("<Configure>", self._resize)
        self.content.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=(0, 0, e.width, e.height))
        )
        horizontal = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.canvas.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        vertical = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(
            xscrollcommand=lambda a, b: self._set_range(horizontal, a, b),
            yscrollcommand=lambda a, b: self._set_range(vertical, a, b),
        )
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind(event, self._wheel, add="+")
        root.bind("<FocusIn>", self._reveal_focus, add="+")

    def _resize(self, event: tk.Event) -> None:
        self.content.columnconfigure(0, minsize=event.width)
        self.content.rowconfigure(0, minsize=event.height)

    @staticmethod
    def _set_range(bar: ttk.Scrollbar, start: str, end: str) -> None:
        if float(start) <= 0 and float(end) >= 1:
            bar.grid_remove()
        else:
            bar.set(start, end)
            bar.grid()

    def _wheel(self, event: tk.Event) -> None:
        if isinstance(event.widget, (tk.Text, ttk.Combobox, ttk.Spinbox)):
            return
        self.canvas.yview_scroll(-48 if event.num == 4 or event.delta > 0 else 48, "units")

    def reset(self) -> None:
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)

    def _reveal_focus(self, event: tk.Event) -> None:
        widget = event.widget
        if not isinstance(widget, tk.Widget) or isinstance(widget, (tk.Canvas, ttk.Frame, ttk.Scrollbar)):
            return

        def distance(start: int, length: int, available: int) -> int:
            if start < 0:
                return start - 8
            if start + length > available:
                return start + length - available + 8
            return 0

        x = widget.winfo_rootx() - self.canvas.winfo_rootx()
        y = widget.winfo_rooty() - self.canvas.winfo_rooty()
        self.canvas.xview_scroll(distance(x, widget.winfo_width(), self.canvas.winfo_width()), "units")
        self.canvas.yview_scroll(distance(y, widget.winfo_height(), self.canvas.winfo_height()), "units")


class DesktopApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Moviu Print Server")
        self.config = load_config()
        self.controller = ServerController(self.config)
        self.bridge_status_queue: SimpleQueue[str] = SimpleQueue()
        self.bridge_controller = UsbBridgeController(on_status=self._update_bridge_status)
        self.activity_feed = ActivityFeed()
        self.ui_callback_queue: SimpleQueue[Callable[[], None]] = SimpleQueue()
        self._closing = False
        self._update_busy = False
        self._startup_panel: UpdateProgressPanel | None = None
        self._staged_update_path: Path | None = None
        self._update_dialog: UpdateProgressDialog | UpdateProgressPanel | None = None
        self._update_install_lock = threading.Lock()
        self._update_thread: threading.Thread | None = None
        self._server_start_token: object | None = None
        self._setup_wizard: SetupWizard | None = None
        _ensure_streams()
        self._setup_logging()
        self._set_window_icon()
        self._setup_theme()
        self._build_ui()
        self._configure_window_hooks()
        self._register_signal_handlers()
        self.tray = SystemTray(
            on_show=lambda: self._queue_ui_callback(self._restore_from_tray),
            on_exit=lambda: self._queue_ui_callback(self._do_exit),
        )
        self._check_single_instance()
        self._begin_startup()

    def _begin_startup(self) -> None:
        # A helper restart completes this launch. A rollback must not retry in a loop.
        replaced = bool(os.environ.get("MOVIU_UPDATE_READY_FILE"))
        restored = os.environ.pop("MOVIU_UPDATE_ROLLED_BACK", "") == "1"
        if replaced or restored:
            self._start_configured_app()
            acknowledge_update_startup()
            if restored:
                self._set_update_status(f"Se restauró v{VERSION}")
                logging.warning("Se restauró la versión anterior de Moviu")
            return

        if getattr(sys, "frozen", False):
            # Wait before accepting print jobs or letting the user edit settings.
            self.viewport.pack_forget()
            self._startup_panel = UpdateProgressPanel(self.root)
            self._startup_panel.pack(expand=True)
            self._background_update_check()
        else:
            self._start_configured_app()
            self.root.after(3000, self._background_update_check)

    def _finish_startup_check(self) -> None:
        if self._startup_panel is None or self._closing:
            return
        self._startup_panel.destroy()
        self._startup_panel = None
        self._update_dialog = None
        self.viewport.pack(fill=tk.BOTH, expand=True)
        self._start_configured_app()

    def _start_configured_app(self) -> None:
        if self.config.setup_completed:
            self._apply_autostart(self.config.auto_start, notify=False)
            self._maybe_autostart_server()
            self._maybe_autostart_bridge()
        else:
            self.root.after_idle(self.open_setup_wizard)

    def _set_window_icon(self) -> None:
        """Apply the branded icon to the Tk window and Windows taskbar."""
        try:
            self._window_icon = ImageTk.PhotoImage(load_app_icon(256), master=self.root)
            self.root.iconphoto(True, self._window_icon)
            if sys.platform.startswith("win"):
                self.root.iconbitmap(default=str(APP_ICON_ICO_PATH))
        except (OSError, tk.TclError):
            logging.exception("No se pudo cargar el icono de Moviu Print Server")

    def _check_single_instance(self) -> None:
        """Prevent multiple instances and bring the existing one to focus."""
        self.instance_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.instance_port = 29170  # Dedicated port for instance signaling
        
        try:
            # Try to bind to the port
            self.instance_socket.bind(('127.0.0.1', self.instance_port))
            self.instance_socket.listen(1)
            
            # If successful, start a listener thread to handle 'show' signals
            def listen_for_other_instances():
                while True:
                    try:
                        conn, _ = self.instance_socket.accept()
                        data = conn.recv(1024).decode('utf-8')
                        if data == "SHOW":
                            self._queue_ui_callback(self._restore_from_tray)
                        conn.close()
                    except Exception:
                        break
            
            threading.Thread(target=listen_for_other_instances, daemon=True).start()
            
        except socket.error:
            # Another instance is already running
            try:
                # Signal the existing instance to show itself
                client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                client.connect(('127.0.0.1', self.instance_port))
                client.sendall(b"SHOW")
                client.close()
            except Exception:
                pass
            
            # Exit the current instance
            sys.exit(0)

    def _build_ui(self) -> None:
        self.host_var = tk.StringVar(value=self.config.bind_host)
        self.allow_without_api_key_var = tk.BooleanVar(value=self.config.allow_without_api_key)
        self.local_network_buttons: list[ttk.Button] = []
        self.port_var = tk.StringVar(value=str(self.config.port))
        self.printer_host_var = tk.StringVar(value=self.config.printer_host)
        self.printer_port_var = tk.StringVar(value=str(self.config.printer_port))
        self.printer_width_var = tk.StringVar(value=printer_width_label(self.config.printer_width))
        self.printer_gamma_var = tk.IntVar(value=self.config.printer_gamma)
        self.cut_margin_lines_var = tk.StringVar(value=str(self.config.cut_margin_lines))
        self.printer_gamma_str = tk.StringVar(value=str(self.config.printer_gamma))
        
        def _update_gamma_str(*args):
            self.printer_gamma_str.set(str(self.printer_gamma_var.get()))
        self.printer_gamma_var.trace_add("write", _update_gamma_str)

        self.api_key_var = tk.StringVar(value=self.config.api_key)
        self.simulate_var = tk.BooleanVar(value=self.config.simulate_printer)
        self.auto_start_var = tk.BooleanVar(value=self.config.auto_start)
        self.server_autostart_var = tk.BooleanVar(value=self.config.server_autostart)
        self.default_interface_mode_var = tk.StringVar(value=self.config.default_interface_mode)

        self.bridge_enabled_var = tk.BooleanVar(value=self.config.usb_bridge_enabled)
        self.bridge_port_var = tk.StringVar(value=str(self.config.usb_bridge_port))
        self.bridge_printer_var = tk.StringVar(value=self.config.usb_bridge_printer)
        self.bridge_autostart_var = tk.BooleanVar(value=self.config.usb_bridge_autostart)
        self.bridge_status_var = tk.StringVar(value="Puente detenido")
        self.available_printers: list[str] = []
        self.help_tooltips: list[HelpTooltip] = []
        display_host = self.config.host if self.config.host != "0.0.0.0" else get_local_ip()
        self.full_url_var = tk.StringVar(value=f"https://{display_host}:{self.config.port}")
        self.certificate_url_var = tk.StringVar(
            value=certificate_portal_url(
                self.config.host,
                certificate_http_port(self.config.port),
                display_host,
            )
        )
        self.printer_route_var = tk.StringVar(
            value=printer_route_label(
                self.config.printer_host,
                self.config.printer_port,
                self.config.usb_bridge_enabled,
                self.config.usb_bridge_port,
            )
        )

        self.viewport = DesktopViewport(self.root)
        self.viewport.pack(fill=tk.BOTH, expand=True)
        self._brand_icon = ImageTk.PhotoImage(load_app_icon(40), master=self.root)
        self.server_badge_var = tk.StringVar(value="Servidor detenido")
        self.status_desc_var = tk.StringVar(value="Inicia el servidor para recibir trabajos.")
        self.simple_action_var = tk.StringVar()
        self.server_icons: list[ttk.Label] = []
        self.activity_message_vars = [tk.StringVar() for _ in range(4)]
        self.activity_time_vars = [tk.StringVar() for _ in self.activity_message_vars]
        self.activity_dots: list[list[ttk.Label]] = [[] for _ in self.activity_message_vars]

        self.layout_shell = ttk.Frame(self.viewport.content)
        self.layout_shell.grid(row=0, column=0, sticky="nsew")
        self.layout_shell.rowconfigure(0, weight=1)
        self.layout_shell.columnconfigure(1, weight=1)
        self._build_sidebar()

        compact = self.root.winfo_screenheight() < 760
        center = ttk.Frame(self.layout_shell, padding=(26, 9 if compact else 20))
        center.grid(row=0, column=1, sticky="nsew")
        center.rowconfigure(1, weight=1)
        center.columnconfigure(0, weight=1)

        topbar = ttk.Frame(center)
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 8 if compact else 18))
        self.page_title_var = tk.StringVar()
        ttk.Label(topbar, textvariable=self.page_title_var, style="PageTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(
            topbar, text="Modo fácil", style="Footer.TButton", command=lambda: self._show_interface_mode("simple")
        ).pack(side=tk.RIGHT)
        self._theme_picker(topbar)
        self.update_link_var = tk.StringVar()
        self.update_label = ttk.Label(
            topbar, textvariable=self.update_link_var, cursor="hand2", style="Update.TLabel"
        )
        self.update_label.pack(side=tk.RIGHT, padx=16)
        self.update_label.bind("<Button-1>", lambda _event: self._on_update_click())

        self.pages: dict[str, ttk.Frame] = {}
        for destination, _label in NAV_ITEMS:
            page = ttk.Frame(center)
            self.pages[destination] = page

        self.queue_monitor = QueueMonitor(self.root, self.theme, self._queue_ui_callback)
        self._build_home_page(self.pages["home"])
        self._build_activity_page(self.pages["activity"])
        self._build_printers_page(self.pages["printers"])
        self._build_connection_page(self.pages["connection"])
        self._build_settings_page(self.pages["settings"])
        self._build_help_page(self.pages["help"])
        self._update_access_controls()
        self._show_page("home")
        self._build_simple_view()
        self.server_badge_var.trace_add("write", lambda *_args: self._sync_server_state())
        self.full_url_var.trace_add("write", lambda *_args: self._refresh_simple_connection())
        self._sync_server_state()
        self._show_interface_mode(self.config.default_interface_mode)

        self.refresh_printers(initial=True)
        self._refresh_activity_summary()
        self._poll_background_events()

    def _build_sidebar(self) -> None:
        sidebar = ttk.Frame(self.layout_shell, style="Surface.TFrame", padding=(14, 22))
        sidebar.grid(row=0, column=0, sticky="ns")
        brand = ttk.Frame(sidebar, style="Surface.TFrame")
        brand.pack(anchor="w", padx=10, pady=(0, 26))
        ttk.Label(brand, image=self._brand_icon).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(brand, text="moviu", style="Brand.TLabel").pack(anchor="w")
        ttk.Label(brand, text="Print Server", style="BrandMeta.TLabel").pack(anchor="w")

        self.nav_buttons: dict[str, ttk.Button] = {}
        for destination, label in NAV_ITEMS:
            if destination == "help":
                ttk.Frame(sidebar, style="Surface.TFrame").pack(expand=True)
                ttk.Frame(sidebar, style="Divider.TFrame", height=1).pack(fill=tk.X, pady=14)
            elif destination == "printers":
                ttk.Label(sidebar, text="AJUSTES", style="NavSection.TLabel").pack(
                    anchor="w", padx=12, pady=(24, 6)
                )
            button = ttk.Button(
                sidebar, text=f"  {label}", style="Nav.TButton", width=16,
                compound=tk.LEFT, command=lambda page=destination: self._show_page(page),
            )
            button.pack(fill=tk.X, pady=2)
            self.nav_buttons[destination] = button
        ttk.Label(sidebar, text=f"Moviu  v{VERSION}", style="BrandMeta.TLabel").pack(
            anchor="w", padx=12, pady=(10, 0)
        )

    def _build_simple_view(self) -> None:
        self.simple_shell = ttk.Frame(self.viewport.content, padding=(24, 20))
        self.simple_shell.bind(
            "<Configure>",
            lambda event: self.simple_shell.configure(
                padding=(max(24, (event.width - round(900 * self.ui_scale)) // 2),
                         max(20, (event.height - round(720 * self.ui_scale)) // 2))
            ),
        )
        self.simple_shell.columnconfigure(0, weight=1)
        self.simple_shell.rowconfigure(4, weight=1)
        header = ttk.Frame(self.simple_shell)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, image=self._brand_icon, style="Simple.Brand.TLabel").pack(side=tk.LEFT)
        ttk.Label(header, text="moviu", style="Simple.Brand.TLabel").pack(
            side=tk.LEFT, padx=8
        )
        ttk.Button(
            header, text="Modo avanzado", style="Footer.TButton", command=lambda: self._show_interface_mode("advanced")
        ).pack(side=tk.RIGHT)
        self._theme_picker(header)
        self.simple_action_btn = self._server_control(self.simple_shell, simple=True)

        connection = self._card(self.simple_shell, padding=(18, 12))
        connection.grid(row=2, column=0, sticky="ew", pady=12)
        connection.columnconfigure(0, weight=1)
        self.simple_ip_var = tk.StringVar()
        self.simple_ip_port_var = tk.StringVar()
        self.simple_copy_status_var = tk.StringVar()
        ttk.Label(connection, text="IP de Moviu", style="FieldLabel.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(connection, textvariable=self.simple_ip_var, style="Metric.TLabel").grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Label(connection, textvariable=self.simple_ip_port_var, style="Muted.TLabel").grid(
            row=2, column=0, sticky="w"
        )
        copy_actions = ttk.Frame(connection, style="Surface.TFrame")
        copy_actions.grid(row=1, column=1, sticky="e")
        ttk.Button(copy_actions, text="Copiar IP", command=self._copy_moviu_ip).pack(side=tk.LEFT)
        ttk.Button(
            copy_actions, text="Copiar IP con puerto", command=lambda: self._copy_moviu_ip(include_port=True)
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(connection, textvariable=self.simple_copy_status_var, style="Status.TLabel").grid(
            row=2, column=1, sticky="e"
        )
        self.queue_monitor.add_summary(self.simple_shell, row=3)
        self._activity_summary(self.simple_shell, simple=True)

    def _server_control(self, page: ttk.Frame, *, simple: bool = False) -> ttk.Button:
        card = self._card(page, padding=(24, 14 if simple else 18))
        card.grid(row=1 if simple else 0, column=0, columnspan=1 if simple else 2, sticky="ew")
        card.columnconfigure(1, weight=1)
        icon = ttk.Label(card)
        icon.grid(row=0, column=0, rowspan=2, padx=(0, 18))
        self.server_icons.append(icon)
        ttk.Label(card, textvariable=self.server_badge_var, style="HeroTitle.TLabel").grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(card, textvariable=self.status_desc_var, style="Muted.TLabel", wraplength=380).grid(
            row=1, column=1, sticky="w", pady=(3, 0)
        )
        action = ttk.Button(
            card, textvariable=self.simple_action_var, compound=tk.LEFT,
            command=self._toggle_simple_server,
        )
        if simple:
            action.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        else:
            action.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
        return action

    def _show_interface_mode(self, mode: str) -> None:
        if mode not in {"simple", "advanced"}:
            raise ValueError("Modo de interfaz inválido")
        for tooltip in self.help_tooltips:
            tooltip.hide()
        self._interface_mode = mode
        self.viewport.reset()
        if mode == "simple":
            self.layout_shell.grid_remove()
            self.simple_shell.grid(row=0, column=0, sticky="nsew")
        else:
            self.simple_shell.grid_remove()
            self.layout_shell.grid()
        self._size_window(mode)

    def _refresh_simple_connection(self) -> None:
        host, port = self._active_api_endpoint()
        address, endpoint = moviu_connection_addresses(host, port, get_local_ip())
        self.simple_ip_var.set(address)
        self.simple_ip_port_var.set(endpoint)

    def _copy_moviu_ip(self, include_port: bool = False) -> None:
        self._refresh_simple_connection()
        value = self.simple_ip_port_var.get() if include_port else self.simple_ip_var.get()
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.simple_copy_status_var.set("IP con puerto copiada" if include_port else "IP copiada")

    def _sync_server_state(self) -> None:
        status = self.server_badge_var.get()
        starting = status == "Iniciando"
        running = status in {"Servidor activo", "Error al detener"}
        self.simple_action_var.set("Iniciando…" if starting else "Detener servidor" if running else "Iniciar servidor")
        icon_color = {"Servidor activo": "green", "Error al detener": "red", "Iniciando": "accent"}.get(status, "muted")
        for icon in self.server_icons:
            icon.configure(image=self.theme.icon("server", icon_color, 38))
        action_icon = self.theme.icon("stop", "red", 16) if running else self.theme.icon("play", "on_primary", 16)
        for button, style in (
            (self.main_action_btn, "Stop.TButton" if running else "Primary.TButton"),
            (self.simple_action_btn, "SimpleStop.Stop.TButton" if running else "SimpleStart.Primary.TButton"),
        ):
            button.configure(state="disabled" if starting else "normal", style=style, image=action_icon)
        self._refresh_simple_connection()

    def _toggle_simple_server(self) -> None:
        if self.controller.thread and self.controller.thread.is_alive():
            self.stop_server()
        else:
            self.start_server()

    def _build_home_page(self, page: ttk.Frame) -> None:
        page.columnconfigure((0, 1), weight=1, uniform="summary")
        page.rowconfigure(3, weight=1)
        self.main_action_btn = self._server_control(page)
        printer = self._card(page)
        printer.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=16)
        self._summary_title(printer, "Impresora", "printers")
        ttk.Label(printer, textvariable=self.printer_host_var, style="Metric.TLabel").pack(
            anchor="w", pady=(14, 4)
        )
        ttk.Label(printer, textvariable=self.printer_route_var, style="Muted.TLabel").pack(anchor="w")
        details = ttk.Frame(printer, style="Surface.TFrame")
        details.pack(fill=tk.X, pady=(14, 0))
        for label, value in (("Puerto", self.printer_port_var), ("Papel", self.printer_width_var)):
            ttk.Label(details, text=label, style="Muted.TLabel").pack(side=tk.LEFT)
            ttk.Label(details, textvariable=value, style="BodyStrong.TLabel").pack(
                side=tk.LEFT, padx=(6, 10)
            )

        ttk.Label(printer, textvariable=self.bridge_status_var, style="Muted.TLabel", width=1).pack(
            fill=tk.X, pady=(6, 0)
        )

        connection = self._card(page)
        connection.grid(row=1, column=1, sticky="nsew", padx=(8, 0), pady=16)
        self._summary_title(connection, "Conexión", "connection")
        ttk.Label(connection, text="URL HTTPS").pack(anchor="w", pady=(14, 6))
        ttk.Entry(connection, textvariable=self.full_url_var, state="readonly").pack(fill=tk.X)
        self.copy_url_btn = ttk.Button(connection, text="Copiar URL", command=self._copy_api_url)
        self.copy_url_btn.pack(anchor="w", pady=(12, 0))
        self.queue_monitor.add_summary(page, row=2, columnspan=2)
        self._activity_summary(page)

    def _summary_title(self, parent: ttk.Frame, title: str, destination: str) -> None:
        heading = ttk.Frame(parent, style="Surface.TFrame")
        heading.pack(fill=tk.X)
        ttk.Label(
            heading, text=f"  {title}", style="CardTitle.TLabel",
            image=self.theme.icon(destination), compound=tk.LEFT,
        ).pack(side=tk.LEFT)
        ttk.Button(
            heading, text="Editar", style="Link.TButton",
            command=lambda: self._show_page(destination),
        ).pack(side=tk.RIGHT)

    def _activity_summary(self, page: ttk.Frame, *, simple: bool = False) -> None:
        card = self._card(page)
        card.grid(row=4 if simple else 3, column=0, columnspan=1 if simple else 2, sticky="nsew")
        card.columnconfigure(1, weight=1)
        ttk.Label(
            card, text="  Actividad reciente", style="CardTitle.TLabel",
            image=self.theme.icon("activity"), compound=tk.LEFT,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        if not simple:
            ttk.Button(
                card, text="Ver todo", style="Link.TButton",
                command=lambda: self._show_page("activity"),
            ).grid(row=0, column=2, sticky="e", pady=(0, 8))
        for index, message in enumerate(self.activity_message_vars):
            dot = ttk.Label(card, style="InfoDot.TLabel")
            dot.grid(row=index + 1, column=0, padx=(0, 10))
            self.activity_dots[index].append(dot)
            ttk.Label(card, textvariable=message, width=1).grid(row=index + 1, column=1, sticky="ew", pady=4)
            ttk.Label(card, textvariable=self.activity_time_vars[index], style="Muted.TLabel").grid(
                row=index + 1, column=2, sticky="e", padx=(12, 0)
            )

    def _build_activity_page(self, page: ttk.Frame) -> None:
        page.rowconfigure(1, weight=1)
        page.columnconfigure(0, weight=1)
        toolbar = self._card(page, padding=(14, 10))
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(toolbar, text="Registro en tiempo real", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Abrir simulaciones", command=self.open_simulations).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Limpiar vista", command=self._clear_log).pack(side=tk.RIGHT, padx=8)

        log_card = self._card(page, padding=12)
        log_card.grid(row=1, column=0, sticky="nsew")
        self.log_widget = tk.Text(
            log_card,
            width=1,
            height=1,
            state="disabled",
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=12,
            font="TkFixedFont",
            highlightthickness=0,
        )
        style_text(self.log_widget)
        self.log_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(log_card, command=self.log_widget.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_widget.configure(yscrollcommand=scrollbar.set)
        self.log_handler.attach(self.log_widget)

    def _settings_layout(self, page: ttk.Frame, note: str = "") -> tuple[ttk.Frame, ttk.Frame]:
        """Two independent groups of controls and one save action for the whole page."""
        page.columnconfigure((0, 1), weight=1, uniform="settings")
        left, right = ttk.Frame(page), ttk.Frame(page)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        footer = ttk.Frame(page)
        footer.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        if note:
            ttk.Label(footer, text=note, style="Hint.TLabel", wraplength=480).pack(side=tk.LEFT)
        ttk.Button(
            footer, text="Guardar cambios", style="Footer.Primary.TButton", command=self.save_settings
        ).pack(side=tk.RIGHT)
        return left, right

    def _section(self, column: ttk.Frame, title: str, help_text: str = "") -> ttk.Frame:
        card = self._card(column, padding=(18, 14))
        card.pack(fill=tk.X, pady=(12 if column.pack_slaves() else 0, 0))
        heading = ttk.Frame(card, style="Surface.TFrame")
        heading.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(heading, text=title, style="CardTitle.TLabel").pack(side=tk.LEFT)
        if help_text:
            self._help_button(heading, help_text).pack(side=tk.LEFT, padx=(8, 0))
        body = ttk.Frame(card, style="Surface.TFrame")
        body.pack(fill=tk.X)
        return body

    def _build_printers_page(self, page: ttk.Frame) -> None:
        left, right = self._settings_layout(page, "Al guardar, el servidor activo se reiniciará.")
        network = self._section(
            left, "Destino", "La impresora predeterminada recibe los trabajos sin destino explícito."
        )
        network.columnconfigure(1, weight=1)
        self._labeled_entry(
            network, 0, "Host o dirección IP", self.printer_host_var,
            "Para USB usa 127.0.0.1. Para imprimir por red, usa la IP de la impresora.",
        )
        self._labeled_entry(
            network, 1, "Puerto", self.printer_port_var,
            "Normalmente es 9100. Para USB debe coincidir con el puerto del puente.",
        )

        paper = self._section(left, "Papel y corte")
        paper.columnconfigure(1, weight=1)
        for row, label in enumerate(("Ancho de papel", "Oscuridad", "Margen de corte")):
            ttk.Label(paper, text=label).grid(row=row, column=0, sticky="w", padx=(0, 14), pady=8)
        self.width_combo = ttk.Combobox(
            paper, textvariable=self.printer_width_var,
            values=[printer_width_label(w) for w in dict.fromkeys((576, 384, self.config.printer_width))],
            width=12, state="readonly",
        )
        self.width_combo.grid(row=0, column=1, columnspan=2, sticky="ew", pady=5)
        ttk.Scale(
            paper, variable=self.printer_gamma_var, from_=200, to=1000, orient=tk.HORIZONTAL,
        ).grid(row=1, column=1, sticky="ew", padx=(0, 8))
        ttk.Label(paper, textvariable=self.printer_gamma_str, width=4).grid(row=1, column=2, sticky="e")
        ttk.Spinbox(
            paper, textvariable=self.cut_margin_lines_var, from_=0, to=20, width=5
        ).grid(row=2, column=1, sticky="ew", padx=(0, 8), pady=5)
        ttk.Label(paper, text="líneas", style="Muted.TLabel").grid(row=2, column=2, sticky="e")
        simulation = ttk.Frame(paper, style="Surface.TFrame")
        simulation.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Checkbutton(
            simulation, text="Simular impresión", variable=self.simulate_var
        ).pack(side=tk.LEFT)
        ttk.Button(
            simulation, text="Abrir carpeta", style="Link.TButton", command=self.open_simulations,
            image=self.theme.icon("folder", size=16), compound=tk.LEFT,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        bridge = self._section(
            right, "Puente USB",
            "Recibe trabajos TCP y los envía a una impresora de Windows. "
            "Usa 127.0.0.1 y el mismo puerto en Destino.",
        )
        ttk.Checkbutton(
            bridge, text="Habilitar puente TCP a USB", variable=self.bridge_enabled_var
        ).pack(anchor="w", pady=(0, 12))
        selector = ttk.Frame(bridge, style="Surface.TFrame")
        selector.pack(fill=tk.X)
        selector.columnconfigure(0, weight=1)
        ttk.Label(selector, text="Impresora USB").grid(row=0, column=0, sticky="w")
        ttk.Button(selector, text="Actualizar", style="Link.TButton", command=self.refresh_printers).grid(
            row=0, column=1, sticky="e"
        )
        self.printer_combo = ttk.Combobox(bridge, textvariable=self.bridge_printer_var, state="readonly")
        self.printer_combo.pack(fill=tk.X, pady=(4, 12))
        ttk.Label(bridge, text="Puerto TCP").pack(anchor="w")
        ttk.Entry(bridge, textvariable=self.bridge_port_var).pack(fill=tk.X, pady=(6, 12))
        ttk.Checkbutton(
            bridge, text="Iniciar al abrir Moviu", variable=self.bridge_autostart_var
        ).pack(anchor="w")
        ttk.Frame(bridge, style="Divider.TFrame", height=1).pack(fill=tk.X, pady=16)
        ttk.Label(bridge, textvariable=self.bridge_status_var, style="Muted.TLabel", wraplength=320).pack(
            anchor="w", pady=(0, 12)
        )
        ttk.Button(bridge, text="Iniciar", command=self.start_bridge).pack(side=tk.LEFT)
        ttk.Button(bridge, text="Detener", command=self.stop_bridge).pack(side=tk.LEFT, padx=(8, 0))

    def _build_connection_page(self, page: ttk.Frame) -> None:
        left, right = self._settings_layout(
            page, "Guarda la red antes de regenerar certificados o habilitar el firewall."
        )
        network = self._section(left, "Red")
        network.columnconfigure(1, weight=1)
        scopes = ttk.Frame(network, style="Surface.TFrame")
        scopes.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        for label, host in (("Solo este equipo", "127.0.0.1"), ("Red local", "0.0.0.0")):
            ttk.Radiobutton(
                scopes, text=label, variable=self.host_var, value=host, command=self._change_connection_scope,
            ).pack(side=tk.LEFT, padx=(0, 14))
        self.api_host_entry = self._labeled_entry(
            network, 1, "Host API", self.host_var,
            "0.0.0.0 acepta conexiones por red. 127.0.0.1 solo permite las de este equipo.",
        )
        self._labeled_entry(
            network, 2, "Puerto API", self.port_var,
            "Puerto HTTPS de Moviu. El portal de certificados usa el puerto siguiente.",
        )
        ttk.Label(network, text="URL HTTPS").grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 5))
        ttk.Entry(network, textvariable=self.full_url_var, state="readonly").grid(
            row=4, column=0, columnspan=2, sticky="ew"
        )

        key = self._section(left, "API key", NO_API_KEY_WARNING)
        ttk.Entry(key, textvariable=self.api_key_var, state="readonly").pack(fill=tk.X)
        actions = ttk.Frame(key, style="Surface.TFrame")
        actions.pack(fill=tk.X, pady=(8, 12))
        ttk.Button(actions, text="Copiar API key", command=self._copy_api_key).pack(side=tk.LEFT)
        ttk.Button(actions, text="Regenerar", command=self.regenerate_api_key).pack(side=tk.LEFT, padx=8)
        ttk.Checkbutton(
            key, text="Permitir impresión sin API key", variable=self.allow_without_api_key_var,
            command=self._change_api_key_mode,
        ).pack(anchor="w")
        ttk.Label(key, text="Solo en redes privadas de confianza.", style="Muted.TLabel").pack(
            anchor="w", padx=(22, 0), pady=(2, 0)
        )

        cert = self._section(
            right, "Certificados",
            "En cada dispositivo cliente, abre el portal e instala el certificado CA para usar HTTPS.",
        )
        ttk.Label(cert, text="Portal de instalación (HTTP)").pack(anchor="w", pady=(0, 5))
        ttk.Entry(cert, textvariable=self.certificate_url_var, state="readonly").pack(fill=tk.X)
        portal = ttk.Frame(cert, style="Surface.TFrame")
        portal.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(portal, text="Abrir portal de instalación", command=self.open_certificate_portal).pack(
            side=tk.LEFT
        )
        ttk.Button(portal, text="Copiar URL", style="Link.TButton", command=self._copy_certificate_url).pack(
            side=tk.LEFT, padx=(8, 0)
        )
        ttk.Frame(cert, style="Divider.TFrame", height=1).pack(fill=tk.X, pady=12)
        for label, command in (
            ("Generar certificados SSL", self.generate_certs),
            ("Instalar en Windows", self.install_cert_locally),
            ("Exportar certificado CA", self.export_cert),
        ):
            ttk.Button(cert, text=label, command=command).pack(fill=tk.X, pady=3)

        firewall = self._section(right, "Firewall")
        enable = ttk.Button(
            firewall, text="Habilitar acceso en la red local", command=self.enable_local_network_access
        )
        enable.pack(fill=tk.X)
        self.local_network_buttons.append(enable)
        ttk.Button(firewall, text="Retirar acceso del firewall", command=self.disable_local_network_access).pack(
            fill=tk.X, pady=(6, 0)
        )

    def _build_settings_page(self, page: ttk.Frame) -> None:
        left, right = self._settings_layout(page)
        behavior = self._section(left, "Inicio")
        ttk.Checkbutton(
            behavior, text="Ejecutar Moviu al iniciar sesión", variable=self.auto_start_var
        ).pack(anchor="w", pady=5)
        ttk.Checkbutton(
            behavior, text="Iniciar servidor al abrir Moviu", variable=self.server_autostart_var
        ).pack(anchor="w", pady=5)
        ttk.Frame(behavior, style="Divider.TFrame", height=1).pack(fill=tk.X, pady=14)
        ttk.Label(behavior, text="Al abrir Moviu", style="BodyStrong.TLabel").pack(anchor="w", pady=(0, 8))
        for label, value in (("Modo fácil", "simple"), ("Modo avanzado", "advanced")):
            ttk.Radiobutton(
                behavior, text=label, value=value, variable=self.default_interface_mode_var
            ).pack(side=tk.LEFT, padx=(0, 12))

        appearance = self._section(left, "Apariencia")
        for value in THEMES:
            ttk.Radiobutton(
                appearance, text=THEME_LABELS[value], value=value, variable=self.theme_var,
                command=self._change_theme,
            ).pack(side=tk.LEFT, padx=(0, 12))

        templates = self._section(left, "Plantillas")
        ttk.Button(
            templates, text="Usar plantilla de configuración", command=self.open_setup_wizard
        ).pack(fill=tk.X)

        updates = self._section(right, "Actualizaciones")
        self.update_status_var = tk.StringVar(value=f"Versión instalada: v{VERSION}")
        ttk.Label(updates, textvariable=self.update_status_var, style="InfoBadge.TLabel").pack(anchor="w")
        ttk.Label(
            updates, text="Moviu busca e instala actualizaciones al abrirse.",
            style="Muted.TLabel", wraplength=340,
        ).pack(anchor="w", pady=(10, 0))
        self.update_button = ttk.Button(
            updates, text="Buscar actualizaciones", command=self._manual_update_check
        )
        self.update_button.pack(fill=tk.X, pady=(16, 6))
        ttk.Button(updates, text="Ver novedades", command=self._show_changelog).pack(fill=tk.X)

    def _build_help_page(self, page: ttk.Frame) -> None:
        page.columnconfigure((0, 1), weight=1, uniform="help")
        printer = self._card(page)
        printer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._summary_title(printer, "Impresoras", "printers")
        for label, hint in (
            ("De red", "Indica la IP de la impresora y el puerto TCP, normalmente 9100."),
            ("USB", "Elige la impresora de Windows en el puente USB. "
                    "Usa 127.0.0.1 y el puerto del puente."),
            ("Simulación", "En Impresoras, pulsa Abrir carpeta junto a Simular impresión para ver los archivos."),
        ):
            ttk.Label(printer, text=label, style="BodyStrong.TLabel").pack(anchor="w", pady=(18, 4))
            ttk.Label(printer, text=hint, style="Muted.TLabel", wraplength=320).pack(anchor="w")
        ttk.Button(
            printer, text="Ver ejemplos de impresión",
            command=lambda: webbrowser.open("https://dancolgh.github.io/moviu/#desarrolladores"),
        ).pack(anchor="w", pady=(10, 0))

        connection = self._card(page)
        connection.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._summary_title(connection, "Conexión", "connection")
        ttk.Label(connection, text="Acceso desde otro equipo", style="BodyStrong.TLabel").pack(
            anchor="w", pady=(18, 4)
        )
        ttk.Label(
            connection,
            text="Selecciona Red local, guarda los cambios y habilita el acceso en el firewall. "
                 "Inicia el servidor y usa la URL HTTPS con la API key si está activada.",
            style="Muted.TLabel", wraplength=320,
        ).pack(anchor="w")
        ttk.Label(connection, text="Certificado", style="BodyStrong.TLabel").pack(anchor="w", pady=(18, 4))
        ttk.Label(
            connection, text="Abre el portal en el dispositivo cliente, verifica la huella e instala la CA.",
            style="Muted.TLabel", wraplength=320,
        ).pack(anchor="w")
        ttk.Entry(connection, textvariable=self.certificate_url_var, state="readonly").pack(
            fill=tk.X, pady=(12, 6)
        )
        ttk.Button(connection, text="Copiar URL", command=self._copy_certificate_url).pack(anchor="w")

    def _card(self, parent: ttk.Frame, padding: tuple[int, int] = (18, 16)) -> ttk.Frame:
        return ttk.Frame(parent, style="Card.TFrame", padding=padding)

    def _labeled_entry(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        help_text: str | None = None,
    ) -> ttk.Entry:
        label_frame = ttk.Frame(parent, style="Surface.TFrame")
        label_frame.grid(row=row, column=0, sticky="w", pady=5)
        ttk.Label(label_frame, text=label, style="FieldLabel.TLabel").pack(side=tk.LEFT)
        if help_text:
            self._help_button(label_frame, help_text).pack(side=tk.LEFT, padx=(5, 0))
        entry = ttk.Entry(parent, textvariable=variable, width=12)
        entry.grid(row=row, column=1, sticky="ew", padx=(14, 0), pady=5)
        return entry

    def _help_button(self, parent: tk.Misc, text: str) -> ttk.Button:
        button = ttk.Button(parent, text="?", style="Help.TButton", width=2, takefocus=True)
        self.help_tooltips.append(HelpTooltip(button, text))
        return button

    def _show_page(self, destination: str) -> None:
        self.viewport.reset()
        for tooltip in self.help_tooltips:
            tooltip.pinned = False
            tooltip.hide()
        # Unmap hidden controls so keyboard navigation stays on the active page.
        for key, page in self.pages.items():
            if key == destination:
                page.grid(row=1, column=0, sticky="nsew")
            else:
                page.grid_remove()
        titles = dict(NAV_ITEMS)
        self.page_title_var.set(titles[destination])
        for key, button in self.nav_buttons.items():
            active = key == destination
            button.configure(
                style="NavActive.TButton" if active else "Nav.TButton",
                image=self.theme.icon(key, "accent" if active else "muted"),
            )

    def _refresh_activity_summary(self) -> None:
        if self._closing:
            return
        events = self.activity_feed.recent(len(self.activity_message_vars))
        for index, message_var in enumerate(self.activity_message_vars):
            if index < len(events):
                event = events[index]
                message = event.message.replace("\n", " ")
                message_var.set(message if len(message) <= 82 else f"{message[:79]}...")
                self.activity_time_vars[index].set(event.time_label)
                style = "DangerDot.TLabel" if event.level in {"ERROR", "CRITICAL"} else "InfoDot.TLabel"
                for dot in self.activity_dots[index]:
                    dot.configure(style=style, text="●")
            else:
                message_var.set("Sin actividad reciente" if index == 0 else "")
                self.activity_time_vars[index].set("")
                for dot in self.activity_dots[index]:
                    dot.configure(text="")
        self.root.after(1200, self._refresh_activity_summary)

    def _queue_ui_callback(self, callback: Callable[[], None]) -> None:
        if not self._closing:
            self.ui_callback_queue.put(callback)

    def _poll_background_events(self) -> None:
        if self._closing:
            return

        for message in self.log_handler.drain_pending():
            self.log_handler.append(message)

        while True:
            try:
                bridge_status = self.bridge_status_queue.get_nowait()
            except Empty:
                break
            self.bridge_status_var.set(bridge_status)

        while True:
            try:
                callback = self.ui_callback_queue.get_nowait()
            except Empty:
                break
            callback()
            if self._closing:
                return

        if not self._closing:
            self.root.after(200, self._poll_background_events)

    def _clear_log(self) -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.delete("1.0", tk.END)
        self.log_widget.configure(state="disabled")

    def _background_update_check(self) -> None:
        self._check_for_updates(automatic=True)

    def _manual_update_check(self) -> None:
        self._check_for_updates(automatic=False)

    def _check_for_updates(self, *, automatic: bool) -> None:
        """Run only one check and ignore late results after startup has continued."""
        if self._closing or self._update_busy:
            return
        self._set_update_status("Buscando actualizaciones...", busy=True)
        finished = False

        def _result(info: dict | None, error: Exception | None = None) -> None:
            nonlocal finished
            if self._closing or finished:
                return
            finished = True
            self._handle_update_check(info, automatic=automatic, error=error)
            if automatic and not self._update_busy:
                self._finish_startup_check()

        def _target():
            try:
                info = get_latest_release_info()
            except Exception as exc:  # noqa: BLE001
                self._queue_ui_callback(lambda error=exc: _result(None, error))
            else:
                self._queue_ui_callback(lambda: _result(info))

        # DNS and system proxies can outlast a socket timeout.
        timeout = UpdateError("La consulta tardó demasiado. Vuelve a intentarlo en unos minutos.")
        self.root.after(6000 if automatic else 12000, lambda: _result(None, timeout))
        threading.Thread(target=_target, daemon=True).start()

    def _set_update_status(self, text: str, *, busy: bool | None = None) -> None:
        if busy is not None:
            self._update_busy = busy
        if hasattr(self, "update_status_var"):
            self.update_status_var.set(text)
        if hasattr(self, "update_button"):
            self.update_button.configure(state="disabled" if self._update_busy else "normal")

    def _show_available_update(self, version: str) -> None:
        self.update_link_var.set(f"Actualizar a {version}")
        self._set_update_status(f"Disponible: {version}", busy=False)

    def _handle_update_check(
        self, info: dict | None, *, automatic: bool = False, error: Exception | None = None
    ) -> None:
        if info is None:
            self._set_update_status("No se pudo comprobar la versión", busy=False)
            logging.warning("No se pudo buscar una actualización: %s", error)
            message = (
                str(error) if isinstance(error, UpdateError)
                else "No se pudo consultar la última versión. Revisa tu conexión a internet."
            )
            if not automatic and messagebox.askyesno(
                "Actualizaciones", f"{message}\n\n¿Quieres abrir las descargas de Moviu?"
            ):
                open_release_page(WEBSITE_DOWNLOAD_URL)
            return
        if not is_newer_release(info):
            self.latest_release_info = None
            self.update_link_var.set("")
            self._set_update_status(f"Versión instalada: v{VERSION}", busy=False)
            if not automatic:
                messagebox.showinfo("Actualización", "Ya tienes la última versión instalada.")
            return

        self.latest_release_info = info
        version = str(info["tag_name"])
        self._show_available_update(version)
        supported, reason = self_update_support()
        if not supported:
            if automatic:
                self._set_update_status(f"Descarga manual: {version}")
                logging.info("Actualización manual a %s. %s", version, reason)
            elif messagebox.askyesno(
                "Actualización disponible",
                f"Hay una nueva versión disponible: {version}.\n\n{reason}.\n"
                "¿Deseas abrir la descarga manual?",
            ):
                open_release_page(WEBSITE_DOWNLOAD_URL)
            return

        if automatic or messagebox.askyesno(
            "Instalar actualización",
            f"Se descargará y verificará {version}. Después Moviu se cerrará, "
            "reemplazará el ejecutable y volverá a abrirse.\n\n¿Continuar?",
        ):
            self._download_and_install_update(info)

    def _download_and_install_update(self, info: dict) -> None:
        version = str(info["tag_name"])
        self._set_update_status(f"Descargando {version}...", busy=True)
        self._show_update_progress(version)
        target_dir = Path(sys.executable).resolve().parent
        deferred = threading.Event()
        downloading = True

        def _defer_download() -> None:
            # On a slow connection, let the operator start printing immediately.
            with self._update_install_lock:
                if not downloading or self._closing:
                    return
                deferred.set()
            self._set_update_status("Actualización pospuesta", busy=False)
            self._finish_startup_check()

        panel = self._startup_panel
        if panel is not None:
            panel.offer_deferral(_defer_download)

        def _report_progress(message: str, completed: int, total: int | None) -> None:
            if deferred.is_set():
                raise UpdateError("Actualización pospuesta")
            self._queue_ui_callback(
                lambda: None if deferred.is_set() else self._update_progress_dialog(message, completed, total)
            )

        def _target():
            nonlocal downloading
            try:
                staged_path = download_update(
                    info,
                    target_dir,
                    progress_callback=_report_progress,
                )
            except Exception as exc:  # noqa: BLE001
                self._queue_ui_callback(
                    lambda error=exc: None if deferred.is_set() else self._show_update_error(error)
                )
                return
            with self._update_install_lock:
                downloading = False
                if deferred.is_set():
                    try:
                        staged_path.unlink(missing_ok=True)
                    except OSError:
                        logging.warning("No se pudo eliminar la descarga temporal")
                    return
                self._staged_update_path = staged_path
                closing = self._closing
            if panel is not None:
                self._queue_ui_callback(panel.hide_deferral)
            if closing:
                self._cleanup_staged_update()
                return
            try:
                _report_progress("Comprobando arranque seguro...", 0, None)
                verify_staged_update(staged_path)
                with self._update_install_lock:
                    if self._closing:
                        self._cleanup_staged_update()
                        return
                    _report_progress("Preparando reinicio seguro...", 0, None)
                    launch_self_update(staged_path)
                    self._staged_update_path = None
            except Exception as exc:  # noqa: BLE001
                self._cleanup_staged_update()
                self._queue_ui_callback(lambda error=exc: self._show_update_error(error))
                return
            self._queue_ui_callback(lambda: self._finish_update_install(version))

        self._update_thread = threading.Thread(target=_target, daemon=False)
        self._update_thread.start()

    def _show_update_progress(self, version: str) -> None:
        if self._startup_panel is not None:
            self._startup_panel.begin_install(version)
            self._update_dialog = self._startup_panel
            return
        if self._update_dialog is not None:
            try:
                self._update_dialog.destroy()
            except tk.TclError:
                pass
        self._update_dialog = UpdateProgressDialog(self.root, version)

    def _update_progress_dialog(
        self, message: str, completed: int, total: int | None
    ) -> None:
        if self._update_dialog is not None:
            self._update_dialog.set_progress(message, completed, total)

    def _show_update_error(self, error: Exception) -> None:
        self._set_update_status("La actualización no pudo instalarse", busy=False)
        logging.warning("No se pudo instalar la actualización: %s", error)
        if self._startup_panel is not None:
            self._finish_startup_check()
            return
        if self._update_dialog is not None:
            self._update_dialog.destroy()
            self._update_dialog = None
        if messagebox.askyesno(
            "Error de actualización",
            f"{error}\n\n¿Quieres abrir las descargas de Moviu?",
            parent=self.root,
        ):
            open_release_page(WEBSITE_DOWNLOAD_URL)

    def _finish_update_install(self, version: str) -> None:
        self._set_update_status(f"Instalando {version}...")
        if self._update_dialog is not None:
            self._update_dialog.complete()
        self.root.after(1200, self._do_exit)

    def _on_update_click(self) -> None:
        if self._update_busy:
            return
        info = getattr(self, "latest_release_info", None)
        if info is not None:
            self._handle_update_check(info)
        else:
            self._manual_update_check()

    def _cleanup_staged_update(self) -> None:
        staged_path = getattr(self, "_staged_update_path", None)
        if staged_path is not None:
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                logging.exception("No se pudo eliminar la actualización temporal")
            self._staged_update_path = None

    def _show_changelog(self) -> None:
        """Display the complete changelog bundled with this application version."""
        try:
            content = CHANGELOG_PATH.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            logging.error("No se pudo leer el historial de cambios: %s", exc)
            open_release_page(RELEASES_URL)
            return

        ReleaseNotesDialog(self.root, f"Novedades - v{VERSION.lstrip('v')}", content)

    def open_setup_wizard(self) -> None:
        if self._setup_wizard is not None and self._setup_wizard.winfo_exists():
            self._setup_wizard.lift()
            return
        self._setup_wizard = SetupWizard(
            self.root,
            self.config,
            self.apply_configuration_template,
            on_cancel=self._do_exit if not self.config.setup_completed else None,
            on_manual=self.complete_manual_setup if not self.config.setup_completed else None,
        )

    def complete_manual_setup(self) -> bool:
        """Allow network-printer users to continue with the existing settings UI."""
        self.config.setup_completed = True
        try:
            save_config(self.config)
        except OSError as exc:
            self.config.setup_completed = False
            messagebox.showerror("Configuración", f"No se pudo guardar la configuración: {exc}", parent=self.root)
            return False
        self._show_interface_mode("advanced")
        self._show_page("printers")
        return True

    def apply_configuration_template(
        self, template_id: str, printer_name: str, access_mode: str
    ) -> bool:
        """Apply the wizard's choices after preparing the requested USB listener."""
        try:
            candidate = build_template_config(self.config, template_id, printer_name, access_mode)
            if printer_name not in discover_printers():
                raise ValueError("La impresora ya no está disponible. Vuelve a seleccionarla.")
        except Exception as exc:
            messagebox.showerror("Configuración", str(exc), parent=self.root)
            return False

        server_was_running = bool(self.controller.thread and self.controller.thread.is_alive())
        previous_bridge = self.bridge_controller.server
        warn_without_key = candidate.allow_without_api_key and (
            not self.config.allow_without_api_key
            or (not is_local_network_bind(self.config.bind_host) and is_local_network_bind(candidate.bind_host))
        )
        if server_was_running and not self.stop_server():
            messagebox.showerror(
                "Configuración", "No se pudo detener el servidor para aplicar la plantilla.", parent=self.root
            )
            return False
        self.stop_bridge()
        try:
            self.bridge_controller.start(
                printer_name, candidate.usb_bridge_port,
                host=candidate.bind_host,
            )
            save_config(candidate)
        except Exception as exc:
            logging.exception("No se pudo aplicar la plantilla de configuración")
            self.stop_bridge()
            try:
                if previous_bridge is not None:
                    self.bridge_controller.start(
                        previous_bridge.printer_name, previous_bridge.port, host=previous_bridge.host
                    )
                if server_was_running:
                    self.start_server(save=False)
            except Exception:
                logging.exception("No se pudieron restaurar los servicios anteriores")
            messagebox.showerror("Configuración", f"No se pudo aplicar la plantilla: {exc}", parent=self.root)
            return False

        self.config = candidate
        self.controller.config = candidate
        for variable, value in (
            (self.host_var, candidate.host),
            (self.port_var, str(candidate.port)),
            (self.allow_without_api_key_var, candidate.allow_without_api_key),
            (self.api_key_var, candidate.api_key),
            (self.printer_host_var, candidate.printer_host),
            (self.printer_port_var, str(candidate.printer_port)),
            (self.printer_width_var, printer_width_label(candidate.printer_width)),
            (self.printer_gamma_var, candidate.printer_gamma),
            (self.cut_margin_lines_var, str(candidate.cut_margin_lines)),
            (self.simulate_var, candidate.simulate_printer),
            (self.auto_start_var, candidate.auto_start),
            (self.bridge_enabled_var, candidate.usb_bridge_enabled),
            (self.bridge_port_var, str(candidate.usb_bridge_port)),
            (self.bridge_printer_var, candidate.usb_bridge_printer),
            (self.bridge_autostart_var, candidate.usb_bridge_autostart),
            (self.server_autostart_var, candidate.server_autostart),
            (self.default_interface_mode_var, candidate.default_interface_mode),
        ):
            variable.set(value)
        self._update_access_controls()
        self._update_endpoint_url()
        self._show_interface_mode(candidate.default_interface_mode)
        self.start_server(save=False)
        if warn_without_key:
            self._warn_without_api_key()
        if is_local_network_bind(candidate.bind_host):
            try:
                open_local_network_ports(
                    candidate.port, candidate.usb_bridge_port,
                    certificate_port=certificate_http_port(candidate.port),
                )
            except (NetworkAccessError, OSError) as exc:
                logging.exception("La plantilla se aplicó, pero falta habilitar el firewall")
                messagebox.showwarning(
                    "Acceso en red pendiente",
                    "La configuración está guardada. No se pudo habilitar el firewall:\n"
                    f"{exc}\nPuedes reintentarlo desde Conexión → Habilitar acceso en la red local.",
                    parent=self.root,
                )
        logging.info("Plantilla %s aplicada (%s)", template_id, access_mode)
        return True

    def save_settings(self, notify: bool = True, restart_running: bool = True) -> bool:
        server_was_running = bool(self.controller.thread and self.controller.thread.is_alive())
        try:
            allow_without_api_key = self.allow_without_api_key_var.get()
            mode_changed = allow_without_api_key != self.config.allow_without_api_key
            host = self.host_var.get().strip()
            scope_changed = host != self.config.host
            listener_changed = mode_changed or scope_changed
            warn_without_key = allow_without_api_key and (
                mode_changed
                or (not is_local_network_bind(self.config.bind_host) and is_local_network_bind(host))
            )
            port = int(self.port_var.get())
            portal_port = certificate_http_port(port)
            printer_host = self.printer_host_var.get()
            printer_port = int(self.printer_port_var.get())
            
            # Parse printer width
            width_str = self.printer_width_var.get()
            # Extract number if it contains text (e.g. "576 (80mm)")
            match = re.search(r"^\d+", width_str)
            if match:
                printer_width = int(match.group(0))
            else:
                printer_width = int(width_str)

            printer_gamma = int(self.printer_gamma_var.get())
            cut_margin_lines = int(self.cut_margin_lines_var.get())
            if not 0 <= cut_margin_lines <= 20:
                raise ValueError("El margen de corte debe estar entre 0 y 20 líneas")
            simulate_printer = self.simulate_var.get()
            auto_start = self.auto_start_var.get()
            server_autostart = self.server_autostart_var.get()
            default_interface_mode = self.default_interface_mode_var.get()
            if default_interface_mode not in {"simple", "advanced"}:
                raise ValueError("Selecciona un modo de interfaz válido")
            usb_bridge_enabled = self.bridge_enabled_var.get()
            usb_bridge_port = int(self.bridge_port_var.get())
            instance_port = getattr(self, "instance_port", 29170)
            if port == instance_port or portal_port == instance_port:
                raise ValueError("El puerto está reservado para el control interno de Moviu")
            if usb_bridge_enabled and usb_bridge_port in {
                port,
                portal_port,
            }:
                raise ValueError("El puerto del puente coincide con un puerto del servidor")
            usb_bridge_printer = self.bridge_printer_var.get()
            usb_bridge_autostart = self.bridge_autostart_var.get()

            # Stop old listeners before changing authentication or network scope.
            running_bridge = self.bridge_controller.server if scope_changed else None
            if listener_changed and server_was_running:
                if not self.stop_server():
                    messagebox.showerror(
                        "Configuración",
                        "No se pudo detener el servidor para cambiar el modo de acceso. "
                        "Cierra Moviu y vuelve a iniciarlo.",
                    )
                    return False
            if running_bridge:
                self.stop_bridge()
            self.config.host = host
            self.config.allow_without_api_key = allow_without_api_key
            self.config.port = port
            self.config.printer_host = printer_host
            self.config.printer_port = printer_port
            self.config.printer_width = printer_width
            self.config.printer_gamma = printer_gamma
            self.config.cut_margin_lines = cut_margin_lines
            self.config.simulate_printer = simulate_printer
            self.config.auto_start = auto_start
            self.config.server_autostart = server_autostart
            self.config.default_interface_mode = default_interface_mode
            self.config.usb_bridge_enabled = usb_bridge_enabled
            self.config.usb_bridge_port = usb_bridge_port
            self.config.usb_bridge_printer = usb_bridge_printer
            self.config.usb_bridge_autostart = usb_bridge_autostart
            save_config(self.config)
            self._update_access_controls()
            self._apply_autostart(self.config.auto_start, notify=notify)
            if running_bridge:
                self.bridge_controller.start(
                    running_bridge.printer_name,
                    running_bridge.port,
                    host=self.config.bind_host,
                )
            if (restart_running or listener_changed) and server_was_running:
                if not listener_changed and not self.stop_server():
                    messagebox.showerror(
                        "Configuración",
                        "La configuración se guardó, pero el servidor anterior no pudo detenerse. "
                        "Cierra Moviu y vuelve a iniciarlo para aplicar los cambios.",
                    )
                    return False
                self.start_server()
            else:
                self._update_endpoint_url()
            if warn_without_key:
                self._warn_without_api_key()
            if notify:
                detail = (
                    "Configuración guardada. El servidor se está reiniciando."
                    if restart_running and server_was_running
                    else "Configuración guardada"
                )
                messagebox.showinfo("Configuración", detail)
            logging.info("Configuración guardada")
            return True
        except ValueError as exc:
            messagebox.showerror("Error", f"Configuración inválida: {exc}")
            return False
        except OSError as exc:
            logging.exception("No se pudo aplicar la configuración")
            messagebox.showerror("Configuración", f"No se pudo aplicar la configuración: {exc}")
            return False

    def _update_access_controls(self) -> None:
        self.api_host_entry.configure(state="normal")
        for button in self.local_network_buttons:
            button.configure(state="normal")

    def _warn_without_api_key(self) -> None:
        messagebox.showwarning("Impresión sin API key", NO_API_KEY_WARNING)

    def _change_connection_scope(self) -> None:
        if not self.save_settings(notify=False, restart_running=False):
            self.host_var.set(self.config.host)

    def _change_api_key_mode(self) -> None:
        if not self.save_settings(notify=False, restart_running=False):
            self.allow_without_api_key_var.set(self.config.allow_without_api_key)
            self._update_access_controls()

    def regenerate_api_key(self) -> None:
        from secrets import token_hex

        self.config.api_key = token_hex(16)
        self.api_key_var.set(self.config.api_key)
        save_config(self.config)
        messagebox.showinfo("API Key", "Se generó una nueva API key")
        logging.info("Se regeneró la API key")

    def refresh_printers(self, initial: bool = False) -> None:
        try:
            self.available_printers = discover_printers()
        except Exception:
            logging.exception("No se pudieron listar las impresoras instaladas")
            self.available_printers = []
        self.printer_combo["values"] = self.available_printers

        if not self.bridge_printer_var.get() and self.available_printers:
            self.bridge_printer_var.set(self.available_printers[0])

        if not initial and not self.available_printers:
            messagebox.showwarning(
                "Impresoras",
                "No se encontraron impresoras para el puente USB." if sys.platform == "win32"
                else "El puente USB requiere Windows. Puedes ver la cola de Linux en Inicio.",
            )
        if not initial:
            self.save_settings(notify=False, restart_running=False)

    def start_bridge(self) -> None:
        if not self.bridge_enabled_var.get():
            messagebox.showinfo(
                "Puente TCP → USB",
                "Activa «Habilitar puente TCP a USB» antes de iniciarlo.",
            )
            return

        try:
            port = int(self.bridge_port_var.get())
        except ValueError:
            messagebox.showerror("Puerto inválido", "Introduce un puerto numérico para el puente.")
            return

        printer = self.bridge_printer_var.get()
        if not printer:
            messagebox.showerror(
                "Impresora requerida", "Selecciona la impresora USB que recibirá los trabajos."
            )
            return

        try:
            host = self.config.bind_host
            self.bridge_controller.start(printer, port, host=host)
            self._update_bridge_status(f"Escuchando en {host}:{port} → {printer}")
            self.save_settings(notify=False, restart_running=False)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Puente", f"No se pudo iniciar el puente: {exc}")
            logging.exception("Error al iniciar el puente TCP → USB")

    def stop_bridge(self) -> None:
        self.bridge_controller.stop()

    def _update_bridge_status(self, text: str) -> None:
        self.bridge_status_queue.put(text)
        logging.info(text)

    def _maybe_autostart_bridge(self) -> None:
        if self.config.usb_bridge_enabled and (
            self.config.usb_bridge_autostart or self.config.auto_start
        ):
            self.root.after(200, self.start_bridge)

    def _maybe_autostart_server(self) -> None:
        if self.config.server_autostart or self.config.auto_start:
            self.root.after(200, self.start_server)

    def start_server(self, *, save: bool = True) -> None:
        if save and not self.save_settings(notify=False, restart_running=False):
            return
        try:
            self.controller.start()
        except Exception as exc:  # noqa: BLE001
            logging.exception("No se pudo preparar el servidor")
            messagebox.showerror("Servidor", f"No se pudo iniciar el servidor:\n{exc}")
            return

        display_host = self.config.host if self.config.host != "0.0.0.0" else get_local_ip()
        self.status_desc_var.set("Preparando la conexión HTTPS.")
        self.server_badge_var.set("Iniciando")
        self.full_url_var.set(f"https://{display_host}:{self.config.port}")
        token = object()
        self._server_start_token = token
        deadline = time.monotonic() + 10
        self.root.after(100, lambda: self._check_server_started(token, deadline, display_host))

    def _check_server_started(self, token: object, deadline: float, display_host: str) -> None:
        if self._closing or token is not self._server_start_token:
            return
        if (
            self.controller.server
            and self.controller.server.started
            and self.controller.certificate_server
            and self.controller.certificate_server.started
        ):
            self._server_start_token = None
            self.controller.announce_mdns()
            self.status_desc_var.set("Listo para recibir trabajos de impresión.")
            self.server_badge_var.set("Servidor activo")
            logging.info("Servidor iniciado con SSL en %s", display_host)
            return

        threads_alive = bool(
            self.controller.thread
            and self.controller.thread.is_alive()
            and self.controller.certificate_thread
            and self.controller.certificate_thread.is_alive()
        )
        if not threads_alive or time.monotonic() >= deadline:
            self._server_start_token = None
            self.controller.stop()
            self._set_server_stopped_state("No se pudo iniciar el servicio HTTPS.")
            logging.error("El servidor no pudo iniciar en %s:%s", self.config.host, self.config.port)
            messagebox.showerror(
                "Servidor",
                "No se pudo iniciar el servidor HTTPS o el portal HTTP. "
                "Revisa ambos puertos y el registro de actividad.",
            )
            return

        self.root.after(100, lambda: self._check_server_started(token, deadline, display_host))

    def stop_server(self) -> bool:
        self._server_start_token = None
        if not self.controller.stop():
            self.status_desc_var.set("Cierra Moviu para finalizar los servicios en ejecución.")
            self.server_badge_var.set("Error al detener")
            logging.error("El servidor no respondió al apagado")
            return False
        self._set_server_stopped_state(
            "Inicia el servicio para volver a recibir trabajos de impresión."
        )
        logging.info("Servidor detenido")
        return True

    def _set_server_stopped_state(self, description: str) -> None:
        self.status_desc_var.set(description)
        self.server_badge_var.set("Servidor detenido")

    def _update_endpoint_url(self) -> None:
        display_host = self.config.host if self.config.host != "0.0.0.0" else get_local_ip()
        self.full_url_var.set(f"https://{display_host}:{self.config.port}")
        self.certificate_url_var.set(
            certificate_portal_url(
                self.config.host,
                certificate_http_port(self.config.port),
                display_host,
            )
        )
        self.printer_route_var.set(
            printer_route_label(
                self.config.printer_host,
                self.config.printer_port,
                self.config.usb_bridge_enabled,
                self.config.usb_bridge_port,
            )
        )

    def _active_api_endpoint(self) -> tuple[str, int]:
        server = self.controller.server
        if server:
            return server.config.host, int(server.config.port)
        return self.config.host, self.config.port

    def _copy_api_url(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.full_url_var.get())
        self.copy_url_btn.configure(text="Copiada")
        self.root.after(1600, lambda: self.copy_url_btn.configure(text="Copiar URL"))

    def _copy_api_key(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.api_key_var.get())
        messagebox.showinfo("Copiado", "API Key copiada al portapapeles")

    def _copy_certificate_url(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.certificate_url_var.get())
        messagebox.showinfo("Copiado", "URL del portal copiada al portapapeles")

    def _do_exit(self) -> None:
        with self._update_install_lock:
            if self._closing:
                return
            self._closing = True
            if not self._update_busy:
                self._cleanup_staged_update()
        self.stop_server()
        self.stop_bridge()
        self.tray.stop()
        self.root.destroy()

    def _minimize_to_background(self) -> None:
        """Send the window to the system tray instead of closing it."""

        try:
            self.root.withdraw()
        except Exception:
            try:
                self.root.iconify()
            except Exception:
                logging.debug("No se pudo ocultar la ventana; se mantendrá visible")
                return

        self.tray.start()
        logging.info("Ventana enviada a la bandeja del sistema; el servidor sigue activo")

    def _restore_from_tray(self) -> None:
        self.tray.stop()
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
            self._refresh_system_theme()
        except Exception:
            logging.debug("No se pudo restaurar la ventana desde la bandeja")

    def generate_certs(self) -> None:
        restart_server = bool(self.controller.server and self.controller.server.started)
        server_busy = bool(self.controller.thread and self.controller.thread.is_alive())
        if server_busy:
            if not messagebox.askyesno(
                "Reiniciar servidor",
                "Para regenerar los certificados es necesario detener el servidor. ¿Continuar?",
            ):
                return
            self.stop_server()

        cert_hosts = _certificate_hosts(self.config)

        cert_path, key_path = ensure_certificates(
            Path(self.config.ssl_cert_path), 
            Path(self.config.ssl_key_path), 
            cert_hosts,
            force=True
        )
        ca_path = ca_certificate_path(Path(self.config.ssl_cert_path))
        messagebox.showinfo(
            "Certificados",
            f"Certificado de servidor generado en:\n{cert_path}\n\n"
            f"Clave privada del servidor:\n{key_path}\n\n"
            f"Certificado CA (para instalar en tablets/clientes):\n{ca_path}",
        )
        logging.info("Certificados SSL regenerados (CA + servidor)")
        if restart_server:
            self.start_server()

    def export_cert(self) -> None:
        cert_hosts = _certificate_hosts(self.config)

        cert_path, _ = ensure_certificates(
            Path(self.config.ssl_cert_path), Path(self.config.ssl_key_path), cert_hosts
        )
        dest = filedialog.asksaveasfilename(
            defaultextension=".crt",
            filetypes=[("Certificado", "*.crt"), ("PEM", "*.pem"), ("Todos", "*.*")],
            initialfile="moviu_ca.crt",
            initialdir=certificates_folder(),
            title="Exportar certificado CA",
        )
        if dest:
            export_ca_certificate(Path(dest), cert_path)
            messagebox.showinfo(
                "Exportar certificado",
                f"Certificado CA copiado a\n{dest}\n\n"
                "Instálalo en la tablet/cliente para confiar en HTTPS.",
            )
            logging.info("Certificado CA exportado a %s", dest)

    def install_cert_locally(self) -> None:
        cert_hosts = _certificate_hosts(self.config)

        cert_path, _ = ensure_certificates(
            Path(self.config.ssl_cert_path),
            Path(self.config.ssl_key_path),
            cert_hosts,
        )
        ca_path = ca_certificate_path(cert_path)

        if install_certificate_in_system(ca_path):
            messagebox.showinfo(
                "Instalar Certificado",
                "Certificado CA instalado correctamente en el almacén de confianza de Windows.\n\n"
                "Ahora los navegadores de esta PC deberían confiar en la conexión HTTPS."
            )
            logging.info("Certificado CA instalado en el sistema local")
        else:
            messagebox.showerror(
                "Error",
                "No se pudo instalar el certificado CA automáticamente.\n"
                "Intenta ejecutar la aplicación como administrador o exportarlo para instalarlo manualmente."
            )

    def open_certificate_portal(self) -> None:
        if not self.controller.certificate_server or not self.controller.certificate_server.started:
            messagebox.showwarning(
                "Portal de certificado",
                "Inicia el servidor antes de abrir el portal de instalación.",
            )
            return

        ca_path = ca_certificate_path(Path(self.config.ssl_cert_path))
        fingerprint = certificate_sha256_fingerprint(ca_path)
        host, port = self._active_api_endpoint()
        display_host = host if host != "0.0.0.0" else get_local_ip()
        portal_url = certificate_portal_url(host, certificate_http_port(port), display_host)
        logging.info("Abriendo portal público de certificado: %s", portal_url)
        messagebox.showinfo(
            "Huella del certificado Moviu",
            "Comprueba que el portal muestre esta misma huella SHA-256:\n\n"
            f"{fingerprint}",
        )
        webbrowser.open(portal_url)

    def enable_local_network_access(self) -> None:
        running_bridge = self.bridge_controller.server
        running_bridge_port = int(running_bridge.port) if running_bridge else None
        if not self.save_settings(notify=False):
            return

        api_port = self.config.port
        portal_port = certificate_http_port(api_port)
        api_host = self.config.host
        if not is_local_network_bind(api_host):
            messagebox.showerror(
                "Acceso en red local",
                "El servidor está limitado a este equipo. Configura Host API como 0.0.0.0 "
                "y reinicia el servidor antes de habilitar el acceso desde otros dispositivos.",
            )
            return
        bridge_port = running_bridge_port
        if bridge_port is None and self.config.usb_bridge_enabled:
            bridge_port = self.config.usb_bridge_port
        ports = [api_port, portal_port]
        if bridge_port and bridge_port not in ports:
            ports.append(bridge_port)
        port_list = ", ".join(str(port) for port in ports)
        if not messagebox.askyesno(
            "Habilitar acceso en red local",
            "Moviu solicitará permisos de administrador para abrir solo conexiones TCP "
            f"desde la red local hacia los puertos: {port_list}.\n\n¿Deseas continuar?",
        ):
            return

        try:
            result = open_local_network_ports(
                api_port,
                bridge_port,
                certificate_port=portal_port,
            )
        except (NetworkAccessError, ValueError) as exc:
            logging.error("No se pudo habilitar el acceso en la red local: %s", exc)
            messagebox.showerror("Acceso en red local", str(exc))
            return

        if not result.rules_changed:
            logging.info("No hay un firewall activo; no fue necesario crear reglas")
            messagebox.showinfo(
                "Acceso en red local",
                "No hay un firewall activo en el sistema. Moviu ya puede recibir conexiones "
                f"en los puertos TCP {port_list}.",
            )
            return

        logging.info(
            "Acceso local habilitado mediante %s para puertos %s",
            result.firewall,
            port_list,
        )
        messagebox.showinfo(
            "Acceso en red local",
            f"Reglas aplicadas correctamente mediante {result.firewall}.\n\n"
            f"Puertos TCP disponibles para la red local: {port_list}",
        )

    def disable_local_network_access(self) -> None:
        if not messagebox.askyesno(
            "Retirar acceso del firewall",
            "Moviu solicitará permisos de administrador para retirar todas las reglas de "
            "firewall que administra. ¿Deseas continuar?",
        ):
            return
        try:
            result = close_local_network_ports()
        except NetworkAccessError as exc:
            logging.error("No se pudo retirar el acceso del firewall: %s", exc)
            messagebox.showerror("Acceso en red local", str(exc))
            return
        if not result.rules_changed:
            messagebox.showinfo(
                "Acceso en red local",
                "Moviu no tiene reglas de firewall administradas en este equipo.",
            )
            return
        logging.info("Se retiraron las reglas de firewall administradas por Moviu")
        messagebox.showinfo(
            "Acceso en red local",
            "Se retiraron correctamente las reglas de firewall administradas por Moviu.",
        )

    def open_simulations(self) -> None:
        # Some file managers keep xdg-open running until the window closes.
        threading.Thread(target=self._open_simulations_folder, daemon=True).start()

    def _open_simulations_folder(self) -> None:
        sims = CONFIG_DIR / "simulated_jobs"
        try:
            sims.mkdir(parents=True, exist_ok=True)
            logging.info("Abriendo carpeta de simulaciones: %s", sims)
            if os.name == "nt":
                os.startfile(sims)  # type: ignore[attr-defined]
            else:
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                env = os.environ.copy()
                if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
                    env["LD_LIBRARY_PATH"] = env.get("LD_LIBRARY_PATH_ORIG", "")
                subprocess.run([opener, str(sims)], check=True, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            logging.error("No se pudo abrir la carpeta de simulaciones: %s", exc)
            message = f"No se pudo abrir la carpeta de simulaciones:\n{sims}\n\n{exc}"
            self._queue_ui_callback(lambda: messagebox.showerror("Simulaciones", message))

    def run(self) -> None:
        self.root.mainloop()

    def _setup_logging(self) -> None:
        log_file = certificates_folder() / "app.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
            handlers=[
                logging.FileHandler(log_file, encoding="utf-8"),
                logging.StreamHandler(),
            ],
        )
        self.log_handler = _TextHandler(None, self.activity_feed)
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        self.log_handler.setFormatter(formatter)
        logging.getLogger().addHandler(self.log_handler)

    def _setup_theme(self) -> None:
        self.theme_var = tk.StringVar(self.root, value=self.config.theme)
        dark = system_is_dark() if self.config.theme == "system" else self.config.theme == "dark"
        self.theme = DesktopTheme(self.root, dark)
        self._theme_check = None
        self.root.after(4000, self._watch_theme)
        # The minimum layout fits 125% scaling. Leave room for larger fonts on high-DPI screens.
        self.ui_scale = max(1.0, round(self.root.winfo_fpixels("1i") / 120, 2))

    def _theme_picker(self, header: ttk.Frame) -> None:
        picker = ttk.Frame(header)
        picker.pack(side=tk.RIGHT, padx=14)
        for value in THEMES:
            label = THEME_LABELS[value]
            button = ttk.Radiobutton(
                picker, value=value, text=label, variable=self.theme_var, command=self._change_theme,
                style="Appearance.TRadiobutton", cursor="hand2", compound="image",
                image=(self.theme.icon(value, "muted", 18), "selected", self.theme.icon(value, "accent", 18)),
            )
            button.pack(side=tk.LEFT, padx=1)
            hint = "Usar el tema del sistema" if value == "system" else f"Tema {label.lower()}"
            self.help_tooltips.append(HelpTooltip(button, hint))

    def _change_theme(self) -> None:
        value = self.theme_var.get()
        if value == self.config.theme:
            return
        # Do not validate or apply unfinished edits to the server or printer.
        try:
            save_config(replace(self.config, theme=value))
        except OSError as exc:
            self.theme_var.set(self.config.theme)
            messagebox.showerror("Apariencia", f"No se pudo guardar el tema: {exc}")
            return
        self.config.theme = value
        self._theme_check = None
        if value == "system":
            self._refresh_system_theme()
        else:
            self.theme.apply(value == "dark")

    def _watch_theme(self) -> None:
        if self._closing:
            return
        if self.root.winfo_ismapped():
            self._refresh_system_theme()
        self.root.after(4000, self._watch_theme)

    def _refresh_system_theme(self) -> None:
        if self.config.theme != "system" or self._theme_check is not None:
            return
        token = self._theme_check = object()

        def apply(dark: bool) -> None:
            # A manual selection made while the desktop was responding takes precedence.
            if self._theme_check is token:
                self._theme_check = None
                self.theme.apply(dark)

        def read() -> None:
            dark = system_is_dark()
            self._queue_ui_callback(lambda: apply(dark))

        threading.Thread(target=read, name="MoviuAppearance", daemon=True).start()

    def _configure_window_hooks(self) -> None:
        self.root.protocol("WM_DELETE_WINDOW", self._minimize_to_background)

    def _size_window(self, mode: str) -> None:
        """Start each layout centered, leaving space for window and desktop controls."""
        screen_width, screen_height = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        available_width, available_height = screen_width - 24, screen_height - 80
        simple = mode == "simple"
        scale = self.ui_scale
        self.root.minsize(
            min(round((740 if simple else 1050) * scale), available_width),
            min(round(680 * scale), available_height),
        )
        if self.root.state() != "normal":
            return
        if self.root.tk.call("tk", "windowingsystem") == "x11" and self.root.attributes("-zoomed"):
            return
        width = min(round((800 if simple else 1120) * scale), available_width)
        height = min(round((700 if simple else 740) * scale), available_height)
        x, y = (screen_width - width) // 2, (screen_height - height) // 2
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _register_signal_handlers(self) -> None:
        """Allow Ctrl+C/SIGINT to close the app cleanly."""

        def _sigint_handler(_sig: int, _frame: object) -> None:
            self.root.after(0, self._do_exit)

        try:
            signal.signal(signal.SIGINT, _sigint_handler)
        except Exception:
            # Not all platforms allow overriding SIGINT in GUI apps
            logging.debug("SIGINT handler no disponible en esta plataforma")

    def _apply_autostart(self, enabled: bool, notify: bool = True) -> None:
        try:
            configure_autostart(enabled)
        except Exception as exc:  # noqa: BLE001
            logging.error("No se pudo actualizar el autoinicio: %s", exc)
            if notify:
                messagebox.showerror(
                    "Autoinicio",
                    "No se pudo configurar el inicio automático:\n" f"{exc}",
                )
            self.auto_start_var.set(False)
            self.config.auto_start = False
            save_config(self.config)
        else:
            if notify:
                estado = "activado" if enabled else "desactivado"
                logging.info("Autoinicio %s", estado)


class UpdateProgressPanel(ttk.Frame):
    """Shared progress card for startup and on-demand updates."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, style="Card.TFrame", padding=28)
        self._icon = ImageTk.PhotoImage(load_app_icon(40), master=self)
        self.title_var = tk.StringVar(self, value="Moviu Print Server")
        header = ttk.Frame(self, style="Surface.TFrame")
        header.pack(anchor="w", pady=(0, 24))
        ttk.Label(header, image=self._icon).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Label(header, textvariable=self.title_var, style="HeroTitle.TLabel").pack(anchor="w")
        ttk.Label(header, text=f"Versión instalada  ·  v{VERSION}", style="BrandMeta.TLabel").pack(anchor="w")

        self.status_var = tk.StringVar(self, value="Buscando actualizaciones…")
        ttk.Label(
            self,
            textvariable=self.status_var,
            style="BodyStrong.TLabel",
        ).pack(anchor="w")
        self.progress = ttk.Progressbar(
            self,
            mode="indeterminate",
            style="Update.Horizontal.TProgressbar",
            length=440,
        )
        self.progress.pack(fill=tk.X, pady=(12, 8))
        self.detail_var = tk.StringVar(self)
        ttk.Label(
            self,
            textvariable=self.detail_var,
            style="Muted.TLabel",
            wraplength=440,
        ).pack(anchor="w")
        self.progress.start(20)
        self._indeterminate = True
        self._defer_timer: str | None = None

    def begin_install(self, version: str) -> None:
        self.title_var.set(f"Instalando {version}")
        self.status_var.set("Preparando descarga…")
        self.detail_var.set("Moviu comprobará el archivo antes de instalarlo.")

    def offer_deferral(self, command: Callable[[], None]) -> None:
        self._defer = ttk.Button(self, text="Abrir sin actualizar", command=command)
        self._defer_timer = self.after(10000, lambda: self._defer.pack(anchor="e", pady=(14, 0)))

    def hide_deferral(self) -> None:
        if self._defer_timer is not None:
            self.after_cancel(self._defer_timer)
            self._defer_timer = None
            self._defer.destroy()

    def destroy(self) -> None:
        self.hide_deferral()
        self.progress.stop()
        super().destroy()

    def set_progress(self, message: str, completed: int, total: int | None) -> None:
        self.status_var.set(message)
        if total:
            if self._indeterminate:
                self.progress.stop()
                self._indeterminate = False
            self.progress.configure(mode="determinate", maximum=total, value=completed)
            percentage = min(100, int(completed * 100 / total))
            self.detail_var.set(
                f"{completed / (1024 * 1024):.1f} MB de "
                f"{total / (1024 * 1024):.1f} MB ({percentage}%)"
            )
            return

        self.progress.configure(mode="indeterminate")
        if not self._indeterminate:
            self.progress.start(20)
            self._indeterminate = True
        self.detail_var.set("No cierres Moviu mientras termina esta etapa.")

    def complete(self) -> None:
        if self._indeterminate:
            self.progress.stop()
            self._indeterminate = False
        self.progress.configure(mode="determinate", maximum=1, value=1)
        self.status_var.set("Actualización verificada y lista para instalar")
        self.detail_var.set("Moviu se cerrará y volverá a abrirse con la nueva versión.")


class UpdateProgressDialog(tk.Toplevel):
    """Show progress for an update requested from Settings."""

    def __init__(self, parent: tk.Misc, version: str) -> None:
        super().__init__(parent)
        self.title("Actualizando Moviu")
        self.resizable(False, False)
        follow_background(self)
        self.transient(parent)
        self.panel = UpdateProgressPanel(self)
        self.panel.pack(fill=tk.BOTH, expand=True)
        self.panel.begin_install(version)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", lambda: None)

    def set_progress(self, message: str, completed: int, total: int | None) -> None:
        self.panel.set_progress(message, completed, total)

    def complete(self) -> None:
        self.panel.complete()


class ReleaseNotesDialog(tk.Toplevel):
    """A dialog to display release notes with formatted Markdown support."""
    def __init__(self, parent, title, content):
        super().__init__(parent)
        self.title(title)
        self.geometry("700x600")
        follow_background(self)
        
        self.transient(parent)
        self.grab_set()
        
        frame = ttk.Frame(self, padding=20)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text=title, style="PageTitle.TLabel").pack(pady=(0, 20))
        
        text_area = tk.Text(
            frame, 
            wrap=tk.WORD, 
            font=("Segoe UI", 11),
            relief="flat",
            padx=15,
            pady=15,
            borderwidth=0,
            highlightthickness=0
        )
        
        # Configure tags for Markdown-like formatting
        text_area.tag_configure("h1", font=("Segoe UI Bold", 20), spacing1=15, spacing3=10)
        text_area.tag_configure("h2", font=("Segoe UI Bold", 16), spacing1=12, spacing3=8)
        text_area.tag_configure("h3", font=("Segoe UI Bold", 13), spacing1=10, spacing3=5)
        text_area.tag_configure("bold", font=("Segoe UI Bold", 11))
        text_area.tag_configure("bullet", lmargin1=20, lmargin2=40, spacing1=5)
        
        style_text(text_area, ("h1", "h2", "h3", "bold"))

        # Parse and insert content
        for line in content.split('\n'):
            stripped = line.strip()
            if not stripped:
                text_area.insert(tk.END, "\n")
                continue
                
            if line.startswith('# '):
                text_area.insert(tk.END, line[2:] + "\n", "h1")
            elif line.startswith('## '):
                text_area.insert(tk.END, line[3:] + "\n", "h2")
            elif line.startswith('### '):
                text_area.insert(tk.END, line[4:] + "\n", "h3")
            elif stripped.startswith('- ') or stripped.startswith('* '):
                self._insert_formatted(text_area, "  • " + stripped[2:] + "\n", "bullet")
            else:
                self._insert_formatted(text_area, line + "\n")
        
        text_area.configure(state="disabled")
        text_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        scrollbar = ttk.Scrollbar(frame, command=text_area.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        text_area.configure(yscrollcommand=scrollbar.set)
        
        btn_frame = ttk.Frame(self, padding=10)
        btn_frame.pack(fill=tk.X)
        ttk.Button(btn_frame, text="Cerrar", command=self.destroy).pack(side=tk.RIGHT, padx=10)

    def _insert_formatted(self, widget, text, extra_tag=None):
        """Helper to insert text and handle inline bold markers (**text**)."""
        import re
        parts = re.split(r'(\*\*.*?\*\*)', text)
        for part in parts:
            if not part: continue
            tags = [extra_tag] if extra_tag else []
            if part.startswith('**') and part.endswith('**'):
                tags.append("bold")
                widget.insert(tk.END, part[2:-2], tuple(tags))
            else:
                widget.insert(tk.END, part, tuple(tags))

class _TextHandler(logging.Handler):
    """Send log records to a Tkinter Text widget."""

    def __init__(self, widget: tk.Text | None, activity_feed: ActivityFeed) -> None:
        super().__init__()
        self.widget = widget
        self.activity_feed = activity_feed
        self.pending: Queue[str] = Queue(maxsize=1000)

    def attach(self, widget: tk.Text) -> None:
        self.widget = widget
        for message in self.drain_pending():
            self.append(message)

    def emit(self, record: logging.LogRecord) -> None:
        # Keep diagnostics in Actividad without displacing jobs on the home screen.
        summary = getattr(record, "activity_summary", record.getMessage())
        diagnostic = record.name.startswith(("uvicorn.", "moviu_server.mdns", "moviu_server.usb_bridge"))
        if summary and (not diagnostic or record.levelno >= logging.WARNING):
            self.activity_feed.add(record.levelname, summary, record.created)
        try:
            self.pending.put_nowait(self.format(record))
        except Full:
            pass

    def drain_pending(self, limit: int = 200) -> list[str]:
        messages: list[str] = []
        for _index in range(limit):
            try:
                messages.append(self.pending.get_nowait())
            except Empty:
                break
        return messages

    def append(self, msg: str) -> None:
        if not self.widget:
            return
        self.widget.configure(state="normal")
        self.widget.insert(tk.END, msg + "\n")
        self.widget.see(tk.END)
        self.widget.configure(state="disabled")


class SystemTray:
    """Lightweight system tray controller to restore or exit the app."""

    def __init__(self, on_show: Callable[[], None], on_exit: Callable[[], None]) -> None:
        self.on_show = on_show
        self.on_exit = on_exit
        self.icon: pystray.Icon | None = None

    def start(self) -> None:
        if self.icon and self.icon.visible:
            return

        image = self._create_image()
        menu = pystray.Menu(
            pystray.MenuItem("Mostrar", self._handle_show),
            pystray.MenuItem("Salir", self._handle_exit),
        )
        self.icon = pystray.Icon("moviu_print_server", image, "Moviu Print Server", menu)
        self.icon.run_detached()

    def stop(self) -> None:
        if self.icon:
            self.icon.stop()
            self.icon = None

    def _handle_show(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.on_show()

    def _handle_exit(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.stop()
        self.on_exit()

    def _create_image(self) -> Image.Image:
        return load_app_icon(64)


def _ensure_streams() -> None:
    """Guarantee stdout/stderr exist for uvicorn log setup (e.g., frozen builds)."""

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # type: ignore[assignment]


def main() -> None:
    app = DesktopApp()
    app.run()


if __name__ == "__main__":
    main()
