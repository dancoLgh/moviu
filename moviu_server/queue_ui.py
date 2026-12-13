"""Shared print queue monitor for Moviu's two desktop layouts."""

from __future__ import annotations

import logging
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable

from .print_queue import (
    Action, JobState, MaintenanceResult, QueueError, QueueSnapshot, Service, local_backend, maintain,
)
from .ui_theme import DesktopTheme, follow_background


class QueueMonitor:
    def __init__(self, root: tk.Tk, theme: DesktopTheme, post: Callable[[Callable], None]) -> None:
        self.root = root
        self.theme = theme
        self.post = post
        self.backend = local_backend()
        self.title = "Cola de impresión de Linux" if self.backend.system == "CUPS" else "Cola de impresión de Windows"
        self.cards = []
        self.dialog: QueueDialog | None = None
        self.snapshot: QueueSnapshot | None = None
        self._reading = False
        self._confirming = False
        self._working = False
        self._lock = threading.Lock()
        self._last_read = 0.0
        root.after(500, self._tick)

    def add_summary(self, parent: ttk.Frame, row: int, columnspan: int = 1) -> None:
        card = ttk.Frame(parent, style="Card.TFrame", padding=(18, 11))
        card.grid(row=row, column=0, columnspan=columnspan, sticky="ew", pady=(0, 12 if columnspan == 1 else 16))
        card.columnconfigure(1, weight=1)
        ttk.Label(card, image=self.theme.icon("queue", size=24)).grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ttk.Label(card, text=self.title, style="CardTitle.TLabel").grid(row=0, column=1, sticky="w")
        status = ttk.Label(card, text="Consultando…", style="Muted.TLabel")
        status.grid(row=1, column=1, sticky="w", pady=(2, 0))
        button = ttk.Button(card, text="Ver cola", command=self.open)
        button.grid(row=0, column=2, rowspan=2)
        self.cards.append((status, button))

    def _tick(self) -> None:
        visible = (self.dialog and self.dialog.winfo_viewable()) or any(label.winfo_viewable() for label, _ in self.cards)
        if visible and time.monotonic() - self._last_read >= (4 if self.dialog else 12):
            self.refresh()
        self.root.after(1000, self._tick)

    def open(self) -> None:
        if self.dialog is None:
            self.dialog = QueueDialog(self)
            self.dialog.render()
            self.refresh()
        else:
            self.dialog.lift()
            self.dialog.focus_set()

    def refresh(self) -> None:
        if self._reading or self._working or self._confirming:
            return
        self._reading = True

        def read() -> None:
            with self._lock:
                try:
                    snapshot = self.backend.read()
                except Exception:
                    snapshot = QueueSnapshot(Service.UNREACHABLE, detail="No se pudo consultar la cola.")
            self.post(lambda: self._finish_read(snapshot))

        threading.Thread(target=read, name="MoviuPrintQueue", daemon=True).start()

    def _finish_read(self, snapshot: QueueSnapshot) -> None:
        self._reading = False
        if not self._working and not self._confirming:
            self._show(snapshot)

    def _show(self, snapshot: QueueSnapshot) -> None:
        self._last_read = time.monotonic()
        self.snapshot = snapshot
        problem = bool(
            snapshot.problems or snapshot.service in (Service.STOPPED, Service.UNREACHABLE)
            or any(job.state == JobState.ERROR for job in snapshot.jobs)
        )
        summary = snapshot.summary()
        if self.backend.system == "CUPS" and snapshot.service == Service.UNAVAILABLE:
            summary = "CUPS no disponible · La impresión directa no usa esta cola"
        for label, button in self.cards:
            label.configure(text=summary, style="QueueProblem.TLabel" if problem else "Muted.TLabel")
            button.configure(text="Revisar cola" if problem else "Ver cola",
                             style="Primary.TButton" if problem else "TButton")
        if self.dialog:
            self.dialog.render()

    def request(self, action: Action) -> None:
        before, dialog = self.snapshot, self.dialog
        if not before or not dialog or self._working or self._confirming:
            return
        printer = dialog.printer
        if not before.allows(action, printer):
            return
        self._confirming = True
        try:
            confirmed = dialog.confirm(action, before.confirmation(action, printer, self.backend.system))
        finally:
            self._confirming = False
        if not confirmed or self.dialog is not dialog:
            return
        self._working = True
        dialog.notice("Aplicando cambios…")
        dialog.render()

        def apply() -> None:
            with self._lock:
                try:
                    result = maintain(self.backend, before, action, printer)
                except Exception as exc:
                    message = str(exc) if isinstance(exc, QueueError) else "No se pudo completar la acción."
                    result = MaintenanceResult(QueueSnapshot(Service.UNREACHABLE), message, True)
            self.post(lambda: self._finish_action(result))

        threading.Thread(target=apply, name="MoviuQueueMaintenance", daemon=True).start()

    def _finish_action(self, result: MaintenanceResult) -> None:
        self._working = False
        self._show(result.snapshot)
        style = "QueueProblem.TLabel" if result.warning else "QueueSuccess.TLabel"
        logging.log(logging.WARNING if result.warning else logging.INFO, "Cola de impresión · %s", result.message)
        if self.dialog:
            self.dialog.notice(result.message, style)


class QueueDialog(tk.Toplevel):
    def __init__(self, monitor: QueueMonitor) -> None:
        super().__init__(monitor.root)
        self.withdraw()
        self.monitor = monitor
        self.printer: str | None = None
        self.title(f"{monitor.title} · Moviu")
        self.transient(monitor.root)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _event: self._close())
        follow_background(self)
        card = ttk.Frame(self, style="Card.TFrame", padding=(20, 16))
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(3, weight=1)

        header = ttk.Frame(card, style="Surface.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="  " + monitor.title, style="HeroTitle.TLabel",
                  image=monitor.theme.icon("queue", size=26), compound=tk.LEFT).pack(side=tk.LEFT)
        self.refresh = ttk.Button(header, text="Actualizar", command=self._refresh)
        self.refresh.pack(side=tk.RIGHT)
        toolbar = ttk.Frame(card, style="Surface.TFrame")
        toolbar.grid(row=1, column=0, sticky="ew", pady=(16, 12))
        self.selector = ttk.Combobox(toolbar, state="readonly", width=26)
        self.selector.pack(side=tk.LEFT)
        self.selector.bind("<<ComboboxSelected>>", self._select)
        self.status = ttk.Label(toolbar, style="BodyStrong.TLabel")
        self.status.pack(side=tk.RIGHT)
        self.problem = ttk.Label(card, style="Muted.TLabel", justify="left")
        self.problem.grid(row=2, column=0, sticky="ew", pady=(0, 10))

        table = ttk.Frame(card, style="Surface.TFrame")
        table.grid(row=3, column=0, sticky="nsew")
        scale = max(1.0, self.winfo_fpixels("1i") / 105)
        self.tree = ttk.Treeview(table, style="Queue.Treeview", columns=("id", "title", "printer", "state"),
                                 show="headings", selectmode="none", height=6)
        for name, title, width in (
            ("id", "N.º", 60), ("title", "Documento", 255),
            ("printer", "Impresora", 190), ("state", "Estado", 165),
        ):
            self.tree.heading(name, text=title, anchor="w")
            self.tree.column(name, width=round(width * scale), minwidth=45, stretch=name in ("title", "printer"))
        self.tree.bind("<<ThemeChanged>>", self._color_rows)
        self._color_rows()
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.empty = ttk.Label(self.tree, style="Muted.TLabel", justify="center")

        actions = ttk.Frame(card, style="Surface.TFrame")
        actions.grid(row=4, column=0, sticky="ew", pady=14)
        self.buttons = {}
        for action in (Action.ERRORS, Action.CLEAR, Action.RESTART):
            button = ttk.Button(actions, text=action.value, command=lambda value=action: monitor.request(value))
            button.pack(side=tk.RIGHT if action == Action.RESTART else tk.LEFT,
                        padx=(0, 8) if action == Action.ERRORS else 0)
            self.buttons[action] = button
        ttk.Frame(card, style="Divider.TFrame", height=1).grid(row=5, column=0, sticky="ew")
        repair = ttk.Frame(card, style="Surface.TFrame")
        repair.grid(row=6, column=0, sticky="ew", pady=(14, 0))
        repair.columnconfigure(0, weight=1)
        ttk.Label(repair, text="¿Se trabó la impresión?", style="BodyStrong.TLabel").grid(row=0, column=0, sticky="w")
        self.hint = ttk.Label(repair, style="Muted.TLabel", justify="left")
        self.hint.grid(row=1, column=0, sticky="ew", pady=(3, 0), padx=(0, 12))
        self.buttons[Action.REPAIR] = ttk.Button(repair, text=Action.REPAIR.value, style="Stop.TButton",
                                                 command=lambda: monitor.request(Action.REPAIR))
        self.buttons[Action.REPAIR].grid(row=0, column=1, rowspan=2, sticky="e")
        self.result = ttk.Label(card, justify="left")
        self.result.grid(row=7, column=0, sticky="ew", pady=(12, 0))
        self.notice("Aplicando cambios…" if monitor._working else "")
        card.bind("<Configure>", self._wrap)
        self._place(scale)

    def _place(self, scale: float) -> None:
        parent = self.monitor.root
        available_width = self.winfo_screenwidth() - 24
        available_height = self.winfo_screenheight() - 80
        width = min(round(780 * scale), available_width)
        height = min(round(572 * scale), available_height)
        self.minsize(min(width, round(680 * scale)), min(height, round(492 * scale)))
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        self.deiconify()

    def _wrap(self, event: tk.Event) -> None:
        for label in (self.result, self.problem, self.empty):
            label.configure(wraplength=max(150, event.width - 90))
        self.hint.configure(wraplength=max(150, event.width - self.buttons[Action.REPAIR].winfo_reqwidth() - 64))

    def _color_rows(self, _event=None) -> None:
        palette = self.monitor.theme.palette
        self.tree.tag_configure("error", foreground=palette.red, background=palette.danger)

    def _close(self) -> None:
        self.monitor.dialog = None
        self.destroy()

    def _refresh(self) -> None:
        self.notice("")
        self.refresh.state(["disabled"])
        self.monitor.refresh()

    def _select(self, _event=None) -> None:
        self.printer = self.selector.get() if self.selector.current() > 0 else None
        self.notice("")
        self.render()

    def confirm(self, action: Action, message: str) -> bool:
        """Keep destructive actions explicit and localized even on non-Spanish desktops."""
        window = tk.Toplevel(self)
        window.withdraw()
        window.transient(self)
        window.title("Confirmar · Moviu")
        follow_background(window)
        panel = ttk.Frame(window, style="Card.TFrame", padding=20)
        panel.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        label = self.buttons[action].cget("text")
        ttk.Label(panel, text=f"¿{label}?", style="CardTitle.TLabel").pack(anchor="w")
        wrap = min(self.winfo_screenwidth() - 110, max(390, self.winfo_width() * 3 // 5))
        ttk.Label(panel, text=message, wraplength=wrap, justify="left").pack(anchor="w", pady=(12, 20))
        confirmed = False

        def accept() -> None:
            nonlocal confirmed
            confirmed = True
            window.destroy()

        style = "Primary.TButton" if action == Action.RESTART else "Stop.TButton"
        proceed = ttk.Button(panel, text=label, command=accept, style=style)
        proceed.pack(side=tk.RIGHT)
        cancel = ttk.Button(panel, text="Cancelar", command=window.destroy, default="active")
        cancel.pack(side=tk.RIGHT, padx=(0, 10))
        window.bind("<Escape>", lambda _event: window.destroy())
        window.bind("<Return>", lambda _event: accept() if window.focus_get() is proceed else window.destroy())
        window.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - window.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - window.winfo_reqheight()) // 2
        window.geometry(f"+{max(0, x)}+{max(0, y)}")
        window.resizable(False, False)
        window.deiconify()
        window.grab_set()
        cancel.focus_set()
        self.wait_window(window)
        return confirmed

    def notice(self, message: str, style: str = "Status.TLabel") -> None:
        self.result.configure(text=message, style=style)
        if message:
            self.result.grid()
        else:
            self.result.grid_remove()

    def render(self) -> None:
        snapshot = self.monitor.snapshot
        working = self.monitor._working
        names = list(snapshot.printers) if snapshot else []
        # Never expand a selected printer to "all" when it disappears.
        if self.printer and self.printer not in names:
            names.append(self.printer)
        all_printers = "Todas las impresoras"
        if all_printers in names:
            all_printers += " (equipo)"
        self.selector.configure(values=[all_printers, *names],
                                state="disabled" if working or not names else "readonly")
        self.selector.current(names.index(self.printer) + 1 if self.printer else 0)
        self.refresh.state(["disabled"] if working else ["!disabled"])
        jobs = snapshot.visible(self.printer) if snapshot else ()
        errors = any(job.state == JobState.ERROR for job in jobs)
        summary = snapshot.summary(self.printer, show_problem=False) if snapshot else "Consultando…"
        self.status.configure(text=summary, style="QueueProblem.TLabel" if errors else "BodyStrong.TLabel")
        for action, button in self.buttons.items():
            enabled = snapshot and not working and snapshot.allows(action, self.printer)
            button.state(["!disabled"] if enabled else ["disabled"])
        stopped = snapshot and snapshot.service == Service.STOPPED
        self.buttons[Action.RESTART].configure(text="Iniciar servicio" if stopped else Action.RESTART.value)
        self.buttons[Action.ERRORS].configure(style="Primary.TButton" if errors else "TButton")
        self.hint.configure(text="Vacía la cola elegida y reinicia el servicio de impresión de todo el equipo.")
        if snapshot and not snapshot.can_restart:
            self.hint.configure(text="El reinicio del servicio no está disponible en este equipo.")

        position = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for job in jobs:
            title = " ".join(job.title.split()) or "Documento sin nombre"
            self.tree.insert("", tk.END, values=(job.number, title[:200], job.printer, job.state.value),
                             tags=("error",) if job.state == JobState.ERROR else ())
        self.tree.yview_moveto(position)
        detail = snapshot.detail if snapshot else ""
        if snapshot and snapshot.service == Service.RUNNING:
            problems = [f"{name} · {msg}" for name, msg in snapshot.problems.items()
                        if self.printer in (None, name)]
            if problems:
                detail = "   ·   ".join(problems[:2])
            if self.printer and self.printer not in snapshot.printers:
                detail = "La impresora seleccionada ya no está disponible."
        self.problem.grid_remove()
        if jobs:
            self.empty.place_forget()
            if detail:
                self.problem.configure(text=detail)
                self.problem.grid()
        else:
            text = detail or summary
            if snapshot and snapshot.service == Service.RUNNING:
                self.status.configure(text="Servicio activo", style="QueueSuccess.TLabel")
            if snapshot and snapshot.service == Service.UNAVAILABLE:
                text += "\nLas impresiones directas por red no pasan por la cola del sistema."
            self.empty.configure(text=text)
            self.empty.place(relx=0.5, rely=0.58, anchor="center")
