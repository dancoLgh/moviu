"""Shared Tk styles and scalable artwork for the desktop interface."""

from __future__ import annotations

from dataclasses import dataclass
import math
import sys
import tkinter as tk
from tkinter import font, ttk

from PIL import Image, ImageDraw, ImageTk


@dataclass(frozen=True)
class Palette:
    background: str
    surface: str
    ink: str
    body: str
    muted: str
    border: str
    accent: str
    tint: str
    tint_hover: str
    green: str
    red: str
    danger: str
    danger_border: str
    danger_hover: str
    outline: str
    hover: str
    disabled: str
    indicator: str
    primary: str = "#0965f5"
    primary_hover: str = "#0756d1"
    on_primary: str = "#ffffff"


LIGHT = Palette(
    background="#f5f8fc", surface="#ffffff", ink="#101c34", body="#344561",
    muted="#5d6e87", border="#dbe3ef", accent="#075fdf", tint="#eaf2ff",
    tint_hover="#dfebff", green="#087b56", red="#b5283d", danger="#fff1f3",
    danger_border="#ffccd4", danger_hover="#ffe3e9", outline="#cbd6e5",
    hover="#f2f6fc", disabled="#edf2f8", indicator="#889dbb",
)
DARK = Palette(
    background="#0c1321", surface="#151f30", ink="#f0f5ff", body="#c9d6e9",
    muted="#a0b1ca", border="#293951", accent="#78b3ff", tint="#1c3558",
    tint_hover="#24456e", green="#50dbae", red="#ff99a7", danger="#391f2c",
    danger_border="#743545", danger_hover="#512635", outline="#3e526e",
    hover="#213049", disabled="#1c293c", indicator="#8196b4",
)


def _windows_caption(window: tk.Tk | tk.Toplevel, dark: bool) -> None:
    """Ask Windows to match the native title bar where DWM supports it."""
    from ctypes import byref, c_int, c_void_p, sizeof, windll

    try:
        hwnd = c_void_p(int(window.wm_frame(), 0))
        flag = c_int(dark)
        # DWMWA_USE_IMMERSIVE_DARK_MODE
        windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, byref(flag), sizeof(flag))
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass


def follow_background(widget: tk.Tk | tk.Toplevel | tk.Canvas) -> None:
    """Keep a non-ttk surface in sync, including open dialogs."""
    def paint(event=None):
        if event is None or event.widget is widget:
            bg = ttk.Style(widget).lookup("TFrame", "background")
            widget.configure(bg=bg)
            if sys.platform == "win32" and isinstance(widget, (tk.Tk, tk.Toplevel)) and widget.winfo_ismapped():
                _windows_caption(widget, bg == DARK.background)

    widget.bind("<<ThemeChanged>>", paint, add="+")
    if sys.platform == "win32" and isinstance(widget, (tk.Tk, tk.Toplevel)):
        widget.bind("<Map>", paint, add="+")
    paint()


def style_text(widget: tk.Text, headings: tuple[str, ...] = ()) -> None:
    # A Text on a page that has never been mapped doesn't receive ThemeChanged.
    window = widget.winfo_toplevel()

    def paint(event=None):
        if event is not None and event.widget is not window:
            return
        style = ttk.Style(widget)
        ink = style.lookup("BodyStrong.TLabel", "foreground")
        widget.configure(
            bg=style.lookup("TLabel", "background"), fg=style.lookup("TLabel", "foreground"),
            insertbackground=ink, selectbackground=style.lookup(".", "selectbackground"),
            selectforeground=style.lookup(".", "selectforeground"),
        )
        for tag in headings:
            widget.tag_configure(tag, foreground=ink)

    window.bind("<<ThemeChanged>>", paint, add="+")
    paint()


def _symbol(name: str, color: str, size: int) -> Image.Image:
    """Draw on a 24-unit grid with antialiasing, independent of available glyphs."""
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)

    def line(*coords):
        draw.line([n * 4 for n in coords], fill=color, width=8, joint="curve")

    def box(*coords):
        draw.rounded_rectangle([n * 4 for n in coords], radius=8, outline=color, width=8)

    if name == "system":
        box(2, 3, 22, 17)
        line(12, 17, 12, 21)
        line(7, 21, 17, 21)
    elif name == "light":
        draw.ellipse((28, 28, 68, 68), outline=color, width=8)
        for angle in range(0, 360, 45):
            dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            line(12 + dx * 8, 12 + dy * 8, 12 + dx * 11, 12 + dy * 11)
    elif name == "dark":
        draw.arc((9, 9, 87, 87), start=0, end=270, fill=color, width=8)
        draw.arc((41, -9, 105, 55), start=72, end=198, fill=color, width=8)
    elif name == "home":
        line(3, 10, 12, 2, 21, 10, 21, 21, 15, 21, 15, 14, 9, 14, 9, 21, 3, 21, 3, 10)
    elif name == "activity":
        line(1, 12, 6, 12, 10, 3, 15, 21, 18, 12, 23, 12)
    elif name == "folder":
        line(3, 19, 3, 5, 9, 5, 12, 8, 21, 8, 21, 19, 3, 19)
        line(3, 10, 21, 10)
    elif name == "queue":
        box(3, 3, 21, 21)
        for y in (8, 12, 16):
            line(7, y, 9, y)
            line(11, y, 17, y)
    elif name == "printers":
        box(6, 13, 18, 22)
        line(6, 17, 2, 17, 2, 8, 22, 8, 22, 17, 18, 17)
        line(6, 8, 6, 2, 18, 2, 18, 8)
        line(17, 11, 19, 11)
    elif name == "connection":
        box(8, 2, 16, 9)
        box(2, 15, 10, 22)
        box(14, 15, 22, 22)
        line(12, 8, 12, 12)
        line(6, 15, 6, 12, 18, 12, 18, 15)
    elif name == "settings":
        for y, x in ((6, 8), (12, 16), (18, 9)):
            line(2, y, x - 2, y)
            line(x + 2, y, 22, y)
            box(x - 2.5, y - 2.5, x + 2.5, y + 2.5)
    elif name == "help":
        draw.ellipse((5, 5, 91, 91), outline=color, width=8)
        draw.arc((34, 24, 62, 52), start=185, end=465, fill=color, width=8)
        line(12, 12, 12, 15)
        line(12, 17, 12, 19)
    elif name == "server":
        for y in (2, 13):
            box(1, y, 23, y + 9)
            line(5, y + 4.5, 7.5, y + 4.5)
            line(10, y + 4.5, 12.5, y + 4.5)
    elif name == "play":
        draw.polygon((24, 10, 84, 48, 24, 86), fill=color)
    elif name == "stop":
        draw.rounded_rectangle((14, 14, 82, 82), fill=color, radius=12)
    else:
        raise ValueError(name)
    return image.resize((size, size), Image.Resampling.LANCZOS)


class DesktopTheme:
    """Keep the image resources alive for the lifetime of this Tk interpreter."""

    def __init__(self, root: tk.Tk, dark: bool = False) -> None:
        self.root = root
        self.images: list[ImageTk.PhotoImage] = []
        self.symbols: dict[tuple[str, str, int], ImageTk.PhotoImage] = {}
        self.style = ttk.Style(root)
        self.family = font.nametofont("TkDefaultFont", root=root).actual("family")
        self.apply(dark)
        follow_background(root)
        root.bind_class("TCombobox", "<<ThemeChanged>>", self._paint_popdown, add="+")

    def apply(self, dark: bool) -> None:
        # Tk retains each theme's image elements. Build each palette only once.
        name = "moviu-dark" if dark else "moviu-light"
        if self.style.theme_use() == name:
            return
        self.palette = p = DARK if dark else LIGHT
        create = name not in self.style.theme_names()
        if create:
            self.style.theme_create(name, parent="clam")
        self.style.theme_use(name)
        if create:
            self._typography()
            self._surfaces()
            self._fields()
            self._appearance_controls()
            self._wizard()
        for (symbol, role, size), image in self.symbols.items():
            image.paste(_symbol(symbol, getattr(p, role), size))
        self.list_colors = {
            "background": p.surface, "foreground": p.ink, "selectBackground": p.tint,
            "selectForeground": p.accent, "highlightBackground": p.border,
        }
        for option, color in self.list_colors.items():
            self.root.option_add(f"*TCombobox*Listbox.{option}", color)

    def _paint_popdown(self, event: tk.Event) -> None:
        # Tk caches a classic Listbox after the first time a combobox opens.
        path = f"{event.widget}.popdown.f.l"
        if self.root.tk.call("winfo", "exists", path):
            for option, color in self.list_colors.items():
                self.root.tk.call(path, "configure", "-" + option.lower(), color)

    def icon(self, name: str, role: str = "accent", size: int = 20) -> ImageTk.PhotoImage:
        key = (name, role, size)
        if key not in self.symbols:
            image = _symbol(name, getattr(self.palette, role), size)
            self.symbols[key] = ImageTk.PhotoImage(image, master=self.root)
        return self.symbols[key]

    def _typography(self) -> None:
        style, p = self.style, self.palette
        for name, size, color, bg, weight in (
            ("TLabel", 10, p.body, p.surface, "normal"),
            ("Brand.TLabel", 19, p.ink, p.surface, "bold"),
            ("Simple.Brand.TLabel", 19, p.ink, p.background, "bold"),
            ("Error.Hint.TLabel", 9, p.red, p.background, "normal"),
            ("Selected.Muted.TLabel", 9, p.body, p.tint, "normal"),
            ("BrandMeta.TLabel", 9, p.muted, p.surface, "normal"),
            ("NavSection.TLabel", 8, p.muted, p.surface, "bold"),
            ("PageTitle.TLabel", 19, p.ink, p.background, "bold"),
            ("Update.TLabel", 10, p.accent, p.background, "bold"),
            ("HeroTitle.TLabel", 18, p.ink, p.surface, "bold"),
            ("CardTitle.TLabel", 12, p.ink, p.surface, "bold"),
            ("Metric.TLabel", 16, p.ink, p.surface, "bold"),
            ("BodyStrong.TLabel", 10, p.ink, p.surface, "bold"),
            ("FieldLabel.TLabel", 10, p.body, p.surface, "normal"),
            ("Muted.TLabel", 9, p.muted, p.surface, "normal"),
            ("Hint.TLabel", 9, p.muted, p.background, "normal"),
            ("Status.TLabel", 9, p.accent, p.surface, "bold"),
            ("InfoBadge.TLabel", 9, p.accent, p.tint, "bold"),
            ("InfoDot.TLabel", 9, p.accent, p.surface, "normal"),
            ("DangerDot.TLabel", 9, p.red, p.surface, "normal"),
            ("QueueProblem.TLabel", 10, p.red, p.surface, "bold"),
            ("QueueSuccess.TLabel", 10, p.green, p.surface, "bold"),
        ):
            style.configure(name, background=bg, foreground=color, font=(self.family, size, weight))
        style.configure("InfoBadge.TLabel", padding=(8, 4))

    def _rounded(self, fill: str, stroke: str, radius: int) -> ImageTk.PhotoImage:
        # Tk stretches only the middle pixels of each image, keeping corners intact.
        length = 2 * radius + 48
        image = Image.new("RGBA", (length * 4, length * 4))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (0, 0, image.width - 1, image.height - 1), radius=radius * 4,
            fill=fill, outline=stroke, width=4,
        )
        photo = ImageTk.PhotoImage(image.resize((length, length), Image.Resampling.LANCZOS), master=self.root)
        self.images.append(photo)
        return photo

    def _surfaces(self) -> None:
        style, p = self.style, self.palette
        style.configure(
            ".", background=p.background, foreground=p.body, focuscolor=p.accent,
            selectbackground=p.primary, selectforeground=p.on_primary,
        )
        style.configure("TFrame", background=p.background)
        style.configure("App.TFrame", background=p.background)
        style.configure("Surface.TFrame", background=p.surface)
        style.configure("Divider.TFrame", background=p.border)
        style.configure(
            "Queue.Treeview", background=p.surface, foreground=p.body, fieldbackground=p.surface,
            font=(self.family, 10), rowheight=round(self.root.winfo_fpixels("24p")),
            bordercolor=p.border, lightcolor=p.border, darkcolor=p.border,
        )
        style.configure(
            "Queue.Treeview.Heading", font=(self.family, 9, "bold"), padding=(6, 7),
            background=p.background, foreground=p.muted, bordercolor=p.border,
            lightcolor=p.background, darkcolor=p.background, relief="flat",
        )
        style.map("Queue.Treeview.Heading", background=[("active", p.background)])
        style.map("Queue.Treeview", background=[("selected", p.tint)])
        for name, fill, stroke in (("Card", p.surface, p.border), ("SelectedCard", p.tint, p.accent)):
            style.element_create(name, "image", self._rounded(fill, stroke, 14), border=15, padding=0)
            style.layout(f"{name}.TFrame", [(name, {"sticky": "nsew"})])
        for name, fill, stroke, hover, color, padding in (
            ("TButton", p.surface, p.outline, p.hover, p.body, (13, 8)),
            ("Primary.TButton", p.primary, p.primary, p.primary_hover, p.on_primary, (17, 10)),
            ("Stop.TButton", p.danger, p.danger_border, p.danger_hover, p.red, (17, 10)),
            ("Nav.TButton", p.surface, p.surface, p.background, p.body, (13, 11)),
            ("NavActive.TButton", p.tint, p.tint, p.tint_hover, p.accent, (13, 11)),
            ("Link.TButton", p.surface, p.surface, p.tint, p.accent, (6, 4)),
            ("Help.TButton", p.tint, p.tint, p.tint_hover, p.accent, (1, 1)),
        ):
            element = f"{name}.outline"
            style.element_create(
                element, "image", self._rounded(fill, stroke, 8),
                ("disabled", self._rounded(p.disabled, p.border, 8)),
                ("focus", self._rounded(fill, p.ink, 8)),
                ("active", self._rounded(hover, stroke, 8)),
                border=9, padding=0, width=1, height=1,
            )
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})
                ]})
            ]})])
            style.configure(
                name, background=p.surface, foreground=color, padding=padding, width=0,
                anchor="w" if name.startswith("Nav") else "center",
                font=(self.family, 10, "bold" if name != "TButton" else "normal"),
            )
            style.map(name, foreground=[("disabled", p.muted)], background=[("", p.surface)])
        for name in ("Footer.TButton", "Footer.Primary.TButton"):
            style.map(name, background=[("", p.background)])
        style.configure("SimpleStart.Primary.TButton", font=(self.family, 13, "bold"), padding=(22, 14))
        style.configure("SimpleStop.Stop.TButton", font=(self.family, 13, "bold"), padding=(22, 14))

    def _indicator(self, radio: bool, selected: bool) -> ImageTk.PhotoImage:
        p = self.palette
        size = 16
        image = Image.new("RGBA", (88, 64))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (0, 0, 63, 63), radius=32 if radio else 13, width=5,
            fill=p.primary if selected else p.surface, outline=p.accent if selected else p.indicator,
        )
        if selected:
            if radio:
                draw.ellipse((18, 18, 45, 45), fill=p.on_primary)
            else:
                draw.line((13, 31, 26, 44, 51, 19), fill=p.on_primary, width=8, joint="curve")
        photo = ImageTk.PhotoImage(image.resize((size + 6, size), Image.Resampling.LANCZOS), master=self.root)
        self.images.append(photo)
        return photo

    def _fields(self) -> None:
        style, p = self.style, self.palette
        style.element_create(
            "Moviu.field", "image", self._rounded(p.surface, p.outline, 7),
            ("focus", self._rounded(p.surface, p.accent, 7)),
            ("readonly", self._rounded(p.background, p.border, 7)),
            border=8, padding=1, width=1, height=1,
        )
        for name in ("TEntry", "TCombobox", "TSpinbox"):
            # Preserve each native control's text area, keyboard and arrow behaviour.
            layout = style.layout(name)
            layout[-1] = ("Moviu.field", layout[-1][1])
            style.layout(name, layout)
            style.configure(
                name, fieldbackground=p.surface, background=p.surface, foreground=p.ink, insertcolor=p.ink,
                bordercolor=p.border, lightcolor=p.surface, darkcolor=p.surface, padding=7,
                arrowcolor=p.body, arrowsize=14,
            )
            style.map(
                name, background=[("", p.surface)], fieldbackground=[("readonly", p.background)],
                foreground=[("disabled", p.muted), ("readonly", p.body)],
                bordercolor=[("focus", p.accent)], lightcolor=[("focus", p.surface)], darkcolor=[("focus", p.surface)],
            )
        for name in ("TCheckbutton", "TRadiobutton"):
            radio = name == "TRadiobutton"
            indicator = f"Moviu.{name}.indicator"
            style.element_create(
                indicator, "image", self._indicator(radio, False), ("selected", self._indicator(radio, True)),
            )
            layout = style.layout(name)
            layout[0][1]["children"][0] = (indicator, {"side": "left", "sticky": ""})
            style.layout(name, layout)
            style.configure(name, background=p.surface, foreground=p.body, font=(self.family, 10))
            style.map(name, background=[("active", p.surface)], foreground=[("disabled", p.muted), ("active", p.ink)])
        style.configure("Horizontal.TScale", background=p.surface, troughcolor=p.tint, bordercolor=p.border)
        style.configure(
            "TScrollbar", background=p.border, bordercolor=p.surface, lightcolor=p.border,
            darkcolor=p.border, troughcolor=p.background, arrowcolor=p.muted, gripcount=0,
        )
        for name in ("TScrollbar", "Horizontal.TScale"):
            style.map(name, background=[("active", p.indicator)])
        style.configure(
            "Update.Horizontal.TProgressbar", background=p.accent, troughcolor=p.tint,
            bordercolor=p.tint, lightcolor=p.accent, darkcolor=p.accent,
        )

    def _appearance_controls(self) -> None:
        style, p = self.style, self.palette
        style.element_create(
            "Appearance.outline", "image", self._rounded(p.background, p.background, 8),
            ("focus", "selected", self._rounded(p.tint, p.accent, 8)),
            ("focus", self._rounded(p.surface, p.accent, 8)),
            ("selected", self._rounded(p.tint, p.tint, 8)),
            ("active", self._rounded(p.hover, p.outline, 8)),
            border=9, padding=0, width=1, height=1,
        )
        style.layout("Appearance.TRadiobutton", [
            ("Appearance.outline", {"sticky": "nsew", "children": [
                ("Radiobutton.padding", {"sticky": "nsew", "children": [
                    ("Radiobutton.label", {"sticky": "nsew"}),
                ]}),
            ]}),
        ])
        style.configure("Appearance.TRadiobutton", background=p.background, padding=9, anchor="center")
        style.map("Appearance.TRadiobutton", background=[("", p.background)])

    def _wizard(self) -> None:
        style, p = self.style, self.palette
        for step, color, bar in (
            ("Done", p.green, p.green), ("Current", p.accent, p.accent), ("Next", p.muted, p.border),
        ):
            style.configure(f"{step}.BodyStrong.TLabel", background=p.background, foreground=color)
            style.configure(f"{step}.TFrame", background=bar)
        style.configure("Choice.Card.TFrame", background=p.surface)
        style.configure("Choice.SelectedCard.TFrame", background=p.surface)
        style.configure("Wizard.TRadiobutton", font=(self.family, 10, "bold"))
        style.map(
            "Choice.Wizard.TRadiobutton",
            background=[("selected", p.tint), ("!selected", p.surface)],
            foreground=[("selected", p.accent)],
        )
        style.configure(
            "Printer.Treeview", background=p.surface, fieldbackground=p.surface, foreground=p.body,
            bordercolor=p.border, lightcolor=p.surface, darkcolor=p.surface, font=style.lookup("TLabel", "font"),
            rowheight=font.nametofont("TkDefaultFont", root=self.root).metrics("linespace") + 13,
        )
        style.map(
            "Printer.Treeview", bordercolor=[("focus", p.accent)],
            background=[("selected", p.tint)], foreground=[("selected", p.accent)],
        )
