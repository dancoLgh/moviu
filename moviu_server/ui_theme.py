"""Shared Tk styles and scalable artwork for the desktop interface."""

from __future__ import annotations

import tkinter as tk
from tkinter import font, ttk

from PIL import Image, ImageDraw, ImageTk


BACKGROUND = "#f5f8fc"
SURFACE = "#ffffff"
INK = "#101c34"
BODY = "#344561"
MUTED = "#5d6e87"
BORDER = "#dbe3ef"
BLUE = "#0965f5"
PALE_BLUE = "#eaf2ff"
GREEN = "#087b56"
RED = "#b5283d"


def _symbol(name: str, color: str, size: int) -> Image.Image:
    """Draw on a 24-unit grid with antialiasing, independent of available glyphs."""
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)

    def line(*coords):
        draw.line([n * 4 for n in coords], fill=color, width=8, joint="curve")

    def box(*coords):
        draw.rounded_rectangle([n * 4 for n in coords], radius=8, outline=color, width=8)

    if name == "home":
        line(3, 10, 12, 2, 21, 10, 21, 21, 15, 21, 15, 14, 9, 14, 9, 21, 3, 21, 3, 10)
    elif name == "activity":
        line(1, 12, 6, 12, 10, 3, 15, 21, 18, 12, 23, 12)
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

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.images: list[ImageTk.PhotoImage] = []
        self.symbols: dict[tuple, ImageTk.PhotoImage] = {}
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        root.configure(bg=BACKGROUND)
        self.family = font.nametofont("TkDefaultFont", root=root).actual("family")
        self._typography()
        self._surfaces()
        self._fields()

    def icon(self, name: str, color: str = BLUE, size: int = 20) -> ImageTk.PhotoImage:
        key = (name, color, size)
        if key not in self.symbols:
            self.symbols[key] = ImageTk.PhotoImage(_symbol(*key), master=self.root)
        return self.symbols[key]

    def _typography(self) -> None:
        style = self.style
        for name, size, color, bg, weight in (
            ("TLabel", 10, BODY, SURFACE, "normal"),
            ("Brand.TLabel", 19, INK, SURFACE, "bold"),
            ("BrandMeta.TLabel", 9, MUTED, SURFACE, "normal"),
            ("NavSection.TLabel", 8, MUTED, SURFACE, "bold"),
            ("PageTitle.TLabel", 19, INK, BACKGROUND, "bold"),
            ("Update.TLabel", 10, BLUE, BACKGROUND, "bold"),
            ("HeroTitle.TLabel", 18, INK, SURFACE, "bold"),
            ("CardTitle.TLabel", 12, INK, SURFACE, "bold"),
            ("Metric.TLabel", 16, INK, SURFACE, "bold"),
            ("BodyStrong.TLabel", 10, INK, SURFACE, "bold"),
            ("FieldLabel.TLabel", 10, BODY, SURFACE, "normal"),
            ("Muted.TLabel", 9, MUTED, SURFACE, "normal"),
            ("Hint.TLabel", 9, MUTED, BACKGROUND, "normal"),
            ("Status.TLabel", 9, BLUE, SURFACE, "bold"),
            ("InfoBadge.TLabel", 9, "#1456b7", PALE_BLUE, "bold"),
            ("InfoDot.TLabel", 9, BLUE, SURFACE, "normal"),
            ("DangerDot.TLabel", 9, RED, SURFACE, "normal"),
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
        style = self.style
        style.configure("TFrame", background=BACKGROUND)
        style.configure("App.TFrame", background=BACKGROUND)
        style.configure("Surface.TFrame", background=SURFACE)
        style.configure("Divider.TFrame", background=BORDER)
        for name, fill, stroke in (("Card", SURFACE, BORDER), ("SelectedCard", PALE_BLUE, BLUE)):
            style.element_create(name, "image", self._rounded(fill, stroke, 14), border=15, padding=0)
            style.layout(f"{name}.TFrame", [(name, {"sticky": "nsew"})])
        for name, fill, stroke, hover, color, padding in (
            ("TButton", SURFACE, "#ccd7e6", "#f2f6fc", BODY, (13, 8)),
            ("Primary.TButton", BLUE, BLUE, "#0756d1", SURFACE, (17, 10)),
            ("Stop.TButton", "#fff1f3", "#ffccd4", "#ffe3e9", RED, (17, 10)),
            ("Nav.TButton", SURFACE, SURFACE, BACKGROUND, BODY, (13, 11)),
            ("NavActive.TButton", PALE_BLUE, PALE_BLUE, "#dfebff", BLUE, (13, 11)),
            ("Link.TButton", SURFACE, SURFACE, PALE_BLUE, BLUE, (6, 4)),
            ("Help.TButton", PALE_BLUE, PALE_BLUE, "#dfebff", BLUE, (1, 1)),
        ):
            element = f"{name}.outline"
            style.element_create(
                element, "image", self._rounded(fill, stroke, 8),
                ("disabled", self._rounded("#edf2f8", BORDER, 8)),
                ("focus", self._rounded(fill, INK, 8)),
                ("active", self._rounded(hover, stroke, 8)),
                border=9, padding=0, width=1, height=1,
            )
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": "nsew"})
                ]})
            ]})])
            style.configure(
                name, background=SURFACE, foreground=color, padding=padding, width=0,
                anchor="w" if name.startswith("Nav") else "center",
                font=(self.family, 10, "bold" if name != "TButton" else "normal"),
            )
            style.map(name, foreground=[("disabled", MUTED)], background=[("", SURFACE)])
        for name in ("Footer.TButton", "Footer.Primary.TButton"):
            style.map(name, background=[("", BACKGROUND)])
        style.configure("SimpleStart.Primary.TButton", font=(self.family, 13, "bold"), padding=(22, 14))
        style.configure("SimpleStop.Stop.TButton", font=(self.family, 13, "bold"), padding=(22, 14))

    def _indicator(self, radio: bool, selected: bool) -> ImageTk.PhotoImage:
        size = 16
        image = Image.new("RGBA", (88, 64))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (0, 0, 63, 63), radius=32 if radio else 13, width=5,
            fill=BLUE if selected else SURFACE, outline=BLUE if selected else "#9caec6",
        )
        if selected:
            if radio:
                draw.ellipse((18, 18, 45, 45), fill=SURFACE)
            else:
                draw.line((13, 31, 26, 44, 51, 19), fill=SURFACE, width=8, joint="curve")
        photo = ImageTk.PhotoImage(image.resize((size + 6, size), Image.Resampling.LANCZOS), master=self.root)
        self.images.append(photo)
        return photo

    def _fields(self) -> None:
        style = self.style
        style.element_create(
            "Moviu.field", "image", self._rounded(SURFACE, "#cbd6e5", 7),
            ("focus", self._rounded(SURFACE, BLUE, 7)),
            ("readonly", self._rounded(BACKGROUND, BORDER, 7)),
            border=8, padding=1, width=1, height=1,
        )
        for name in ("TEntry", "TCombobox", "TSpinbox"):
            # Preserve each native control's text area, keyboard and arrow behaviour.
            layout = style.layout(name)
            layout[-1] = ("Moviu.field", layout[-1][1])
            style.layout(name, layout)
            style.configure(
                name, fieldbackground=SURFACE, background=SURFACE, foreground=INK, insertcolor=INK,
                bordercolor=BORDER, lightcolor=SURFACE, darkcolor=SURFACE, padding=7,
                arrowcolor=BODY, arrowsize=14,
            )
            style.map(
                name, background=[("", SURFACE)], fieldbackground=[("readonly", BACKGROUND)],
                foreground=[("readonly", BODY)],
                bordercolor=[("focus", BLUE)], lightcolor=[("focus", SURFACE)], darkcolor=[("focus", SURFACE)],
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
            style.configure(name, background=SURFACE, foreground=BODY, font=(self.family, 10))
            style.map(name, background=[("active", SURFACE)], foreground=[("active", INK)])
        style.configure("Wizard.TRadiobutton", font=(self.family, 10, "bold"))
        style.configure("Horizontal.TScale", background=SURFACE, troughcolor=PALE_BLUE, bordercolor=BORDER)
        style.configure(
            "Vertical.TScrollbar", background=BORDER, bordercolor=SURFACE, lightcolor=BORDER,
            darkcolor=BORDER, troughcolor=BACKGROUND, arrowcolor=MUTED, gripcount=0,
        )
        style.configure(
            "Update.Horizontal.TProgressbar", background=BLUE, troughcolor=PALE_BLUE,
            bordercolor=PALE_BLUE, lightcolor=BLUE, darkcolor=BLUE,
        )
