"""Guided first-run configuration using the shared template catalog."""

from __future__ import annotations

import logging
import sys
import tkinter as tk
from tkinter import font, ttk
from typing import Callable

from .config import AppConfig
from .configuration_templates import CONFIGURATION_TEMPLATES, ConfigurationTemplate, get_template
from .network_access import is_local_network_bind
from .ui_theme import BACKGROUND, BLUE, BODY, BORDER, GREEN, MUTED, PALE_BLUE, RED, SURFACE
from .usb_bridge import discover_printers


_STEP_LABELS = {
    "template": "Plantilla",
    "printer": "Impresora",
    "access": "Acceso",
    "review": "Resumen",
}


class SetupWizard(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Misc,
        config: AppConfig,
        on_apply: Callable[[str, str, str], bool],
        on_cancel: Callable[[], None] | None = None,
        on_manual: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Configurar Moviu")
        width, height = 650, 540
        self.minsize(width, height)
        if parent.winfo_ismapped():
            x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        else:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.transient(parent)
        self.on_apply = on_apply
        self.on_cancel = on_cancel
        self.on_manual = on_manual
        self.step = "template"
        template_id = config.configuration_template
        if template_id not in {item.id for item in CONFIGURATION_TEMPLATES}:
            template_id = CONFIGURATION_TEMPLATES[0].id
        self.template_var = tk.StringVar(self, value=template_id)
        self.printer_var = tk.StringVar(
            self, value=config.usb_bridge_printer if config.setup_completed else ""
        )
        mode_id = "local"
        if config.setup_completed and is_local_network_bind(config.bind_host):
            mode_id = "shared_without_key" if config.allow_without_api_key else "shared"
        modes = get_template(template_id).access_modes
        if mode_id not in {mode.id for mode in modes}:
            mode_id = modes[0].id
        self.access_var = tk.StringVar(self, value=mode_id)
        self.error_var = tk.StringVar(self)
        self.printers: list[str] = []

        self.choices: list[tuple[ttk.Radiobutton, ttk.Frame, ttk.Label]] = []
        self._setup_styles()

        shell = ttk.Frame(self, style="App.TFrame", padding=(22, 18))
        shell.pack(fill=tk.BOTH, expand=True)
        self.progress = ttk.Frame(shell, style="App.TFrame")
        self.progress.pack(fill=tk.X, pady=(0, 16))
        self.body = ttk.Frame(shell, style="Card.TFrame", padding=24)
        self.body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            shell, textvariable=self.error_var, style="Hint.TLabel", foreground=RED, wraplength=585
        ).pack(anchor="w", pady=(6, 0))
        footer = ttk.Frame(shell, style="App.TFrame")
        footer.pack(fill=tk.X)
        self.next_button = ttk.Button(
            footer, text="Siguiente", style="Footer.Primary.TButton", command=self.next
        )
        self.next_button.pack(side=tk.RIGHT)
        self.back_button = ttk.Button(footer, text="Atrás", style="Footer.TButton", command=self.back)
        ttk.Button(
            footer, text="Cancelar" if config.setup_completed else "Salir",
            style="Footer.TButton", command=self.cancel,
        ).pack(side=tk.LEFT)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Map>", self._activate_modal, add="+")
        self.render()

    def _setup_styles(self) -> None:
        style = ttk.Style(self)
        style.configure("Choice.Card.TFrame", background=SURFACE)
        style.configure("Choice.SelectedCard.TFrame", background=SURFACE)
        style.map(
            "Choice.Wizard.TRadiobutton",
            background=[("selected", PALE_BLUE), ("!selected", SURFACE)],
            foreground=[("selected", BLUE)],
        )
        style.configure(
            "Printer.Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=BODY,
            bordercolor=BORDER, font=style.lookup("TLabel", "font"),
            rowheight=font.nametofont("TkDefaultFont", root=self).metrics("linespace") + 13,
        )
        style.map(
            "Printer.Treeview", bordercolor=[("focus", BLUE)],
            background=[("selected", PALE_BLUE)], foreground=[("selected", BLUE)],
        )

    def _activate_modal(self, event: tk.Event) -> None:
        # On first launch the parent may still be mapping. Waiting for visibility
        # inside its idle callback can block both windows from ever appearing.
        if event.widget is self:
            self.grab_set()
            self._focus_step()

    @property
    def steps(self) -> tuple[str, ...]:
        modes = get_template(self.template_var.get()).access_modes
        return ("template", "printer", *(("access",) if len(modes) > 1 else ()), "review")

    def _show_progress(self) -> None:
        for child in self.progress.winfo_children():
            child.destroy()
        steps = self.steps
        current = steps.index(self.step)
        for i, name in enumerate(steps):
            segment = ttk.Frame(self.progress, style="App.TFrame")
            segment.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
            color = GREEN if i < current else BLUE if i == current else MUTED
            ttk.Label(
                segment, text=f"{i + 1}   {_STEP_LABELS[name]}", style="BodyStrong.TLabel",
                background=BACKGROUND, foreground=color, width=1, anchor="center",
            ).pack(fill=tk.X, pady=(0, 10))
            tk.Frame(segment, height=3, bg=color if i <= current else BORDER).pack(fill=tk.X)

    def _focus_step(self) -> None:
        if self.step in {"template", "printer"} and self.on_manual is not None and not sys.platform.startswith("win"):
            self.manual_button.focus_set()
        elif self.step == "printer":
            target = self.printer_list if self.printers else self.refresh_button
            target.focus_set()
        elif self.step == "review":
            self.next_button.focus_set()
        else:
            for button, _, _ in self.choices:
                if button.instate(["selected"]):
                    button.focus_set()

    def _heading(self, title: str, description: str) -> None:
        ttk.Label(self.body, text=title, style="HeroTitle.TLabel", wraplength=550).pack(anchor="w")
        ttk.Label(
            self.body, text=description, style="Muted.TLabel", wraplength=550
        ).pack(anchor="w", pady=(6, 16))

    def _choice(self, variable: tk.StringVar, value: str, label: str, description: str) -> None:
        card = ttk.Frame(self.body, style="Choice.Card.TFrame", padding=(14, 10), cursor="hand2")
        card.pack(fill=tk.X, pady=(0, 10))
        # Sibling radio buttons preserve native up/down keyboard navigation.
        button = ttk.Radiobutton(
            self.body, text=label, variable=variable, value=value, cursor="hand2",
            style="Choice.Wizard.TRadiobutton",
            command=self._template_changed if self.step == "template" else self._highlight_choice,
        )
        button.pack(in_=card, fill=tk.X)
        hint = ttk.Label(card, text=description, style="Muted.TLabel", wraplength=490)
        hint.pack(anchor="w", padx=(23, 0), pady=(3, 0))

        def select(_event: tk.Event) -> None:
            button.focus_set()
            button.invoke()

        for widget in (card, hint):
            widget.bind("<Button-1>", select)
        self.choices.append((button, card, hint))

    def _highlight_choice(self) -> None:
        for button, card, hint in self.choices:
            selected = button.instate(["selected"])
            card.configure(style="Choice.SelectedCard.TFrame" if selected else "Choice.Card.TFrame")
            hint.configure(background=PALE_BLUE if selected else SURFACE)

    def _template_changed(self) -> None:
        self.access_var.set(get_template(self.template_var.get()).access_modes[0].id)
        self._show_progress()
        self._highlight_choice()

    def render(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.choices.clear()
        self.error_var.set("")
        self._show_progress()
        if self.step == "template":
            self.back_button.pack_forget()
        else:
            self.back_button.pack(side=tk.RIGHT, padx=8)
        self.next_button.configure(text="Finalizar" if self.step == "review" else "Siguiente", state="normal")
        template = get_template(self.template_var.get())

        if self.step == "template":
            self._heading("Elige una plantilla", "Para impresoras USB instaladas en Windows.")
            for item in CONFIGURATION_TEMPLATES:
                self._choice(self.template_var, item.id, item.label, item.description)
        elif self.step == "printer":
            self._printer_step(template.label)
        elif self.step == "access":
            self._heading("¿Quién puede imprimir?", "Al compartir en la red, Moviu habilitará el acceso en el firewall.")
            for mode in template.access_modes:
                self._choice(self.access_var, mode.id, mode.label, mode.description)
        else:
            self._review_step(template)

        if self.on_manual is not None and self.step in {"template", "printer"}:
            manual = ttk.Frame(self.body, style="Surface.TFrame")
            manual.pack(fill=tk.X, side=tk.BOTTOM, pady=(10, 0))
            ttk.Label(manual, text="Linux o impresoras de red", style="BodyStrong.TLabel").pack(side=tk.LEFT)
            self.manual_button = ttk.Button(manual, text="Configuración manual", command=self.manual)
            self.manual_button.pack(side=tk.RIGHT)
        self._highlight_choice()
        self._focus_step()

    def _review_step(self, template: ConfigurationTemplate) -> None:
        self._heading("Revisa la configuración", "Al finalizar, Moviu guardará los cambios e iniciará los servicios.")
        mode = next(mode for mode in template.access_modes if mode.id == self.access_var.get())
        rows = (
            ("Plantilla", template.label),
            ("Impresora", self.printer_var.get()),
            ("Acceso", "Red local" if mode.shared else "Solo en este equipo"),
            ("API key", "Obligatoria" if mode.requires_api_key else "Desactivada"),
            ("Inicio automático", "Servidor y puente USB al abrir Moviu"),
            ("Vista inicial", "Modo fácil" if template.default_interface_mode == "simple" else "Modo avanzado"),
        )
        summary = ttk.Frame(self.body, style="Surface.TFrame")
        summary.pack(fill=tk.X)
        summary.columnconfigure(1, weight=1)
        for index, (label, value) in enumerate(rows):
            ttk.Label(summary, text=label, style="Muted.TLabel").grid(
                row=index, column=0, sticky="w", padx=(0, 30), pady=7
            )
            ttk.Label(summary, text=value, style="BodyStrong.TLabel", wraplength=370).grid(
                row=index, column=1, sticky="w"
            )

    def _printer_step(self, template_label: str) -> None:
        self._heading(f"Impresora para {template_label}", "Selecciona la impresora que usará el puente USB.")
        devices = ttk.Frame(self.body, style="Surface.TFrame")
        devices.pack(fill=tk.X)
        self.printer_list = ttk.Treeview(
            devices, height=4, style="Printer.Treeview", columns=("printer",), show="", selectmode="browse",
        )
        self.printer_list.bind("<<TreeviewSelect>>", self._select_printer)
        self.printer_list.bind("<Down>", self._start_printer_selection)
        self.printer_list.bind("<Up>", self._start_printer_selection)
        self.scrollbar = ttk.Scrollbar(devices, command=self.printer_list.yview)
        self.printer_list.configure(yscrollcommand=self.scrollbar.set)
        self.printer_hint = ttk.Label(devices, style="Muted.TLabel", wraplength=550)
        self.refresh_button = ttk.Button(
            self.body, text="Actualizar impresoras", style="Link.TButton", command=self.refresh_printers
        )
        self.refresh_button.pack(anchor="w", pady=(8, 0))
        self.refresh_printers()

    def _start_printer_selection(self, event: tk.Event) -> str | None:
        # A treeview ignores arrow keys until a row has focus. Keep the initial
        # choice empty until the user explicitly chooses a printer.
        if not self.printers or self.printer_list.selection():
            return None
        self._focus_printer(self.printers[0 if event.keysym == "Down" else -1])
        return "break"

    def _focus_printer(self, printer: str) -> None:
        self.printer_list.selection_set(printer)
        self.printer_list.focus(printer)
        self.printer_list.see(printer)

    def _select_printer(self, _event: tk.Event) -> None:
        selection = self.printer_list.selection()
        self.printer_var.set(selection[0] if selection else "")
        self._validate_printer()

    def refresh_printers(self) -> None:
        try:
            self.printers = list(dict.fromkeys(discover_printers()))
            if self.printers:
                hint = ""
            elif sys.platform.startswith("win"):
                hint = "No hay impresoras disponibles. Instala una en Windows y actualiza la lista."
            elif self.on_manual is not None:
                hint = "El puente USB requiere Windows. Usa la configuración manual para imprimir en red."
            else:
                hint = "El puente USB requiere Windows. Configura la impresora de red en Impresoras."
        except Exception as exc:
            logging.exception("No se pudieron listar las impresoras del asistente")
            self.printers = []
            hint = f"No se pudieron cargar las impresoras. {exc}"
        self.printer_list.delete(*self.printer_list.get_children())
        for printer in self.printers:
            self.printer_list.insert("", tk.END, iid=printer, values=(printer,))
        if self.printer_var.get() in self.printers:
            self._focus_printer(self.printer_var.get())
        else:
            self.printer_var.set("")
        if len(self.printers) > 4:
            self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        else:
            self.scrollbar.pack_forget()
        if hint:
            self.printer_list.pack_forget()
            self.printer_hint.configure(text=hint)
            self.printer_hint.pack(anchor="w")
        else:
            self.printer_hint.pack_forget()
            self.printer_list.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._validate_printer()

    def _validate_printer(self) -> None:
        self.error_var.set("")
        self.next_button.configure(state="normal" if self.printer_var.get() in self.printers else "disabled")

    def next(self) -> None:
        if self.step == "review":
            self.next_button.configure(state="disabled")
            try:
                applied = self.on_apply(self.template_var.get(), self.printer_var.get(), self.access_var.get())
            finally:
                if self.winfo_exists():
                    self.next_button.configure(state="normal")
            if applied:
                self.grab_release()
                self.destroy()
            else:
                self.error_var.set("No se pudo aplicar la configuración. Inténtalo de nuevo.")
            return
        if self.step == "printer" and self.printer_var.get() not in self.printers:
            self.error_var.set("Selecciona una impresora disponible para continuar.")
            return
        self.step = self.steps[self.steps.index(self.step) + 1]
        self.render()

    def back(self) -> None:
        if self.step != "template":
            self.step = self.steps[self.steps.index(self.step) - 1]
            self.render()

    def cancel(self) -> None:
        self.grab_release()
        self.destroy()
        if self.on_cancel is not None:
            self.on_cancel()

    def manual(self) -> None:
        if self.on_manual is not None and self.on_manual():
            self.grab_release()
            self.destroy()
