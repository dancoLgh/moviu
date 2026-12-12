"""Bounded thermal layouts for literal text and structured sales tickets."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from itertools import zip_longest
from typing import Annotated

from PIL import Image, ImageFont
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator

from .resources import ASSETS_DIR

MAX_TEXT_LENGTH = 16_384
MAX_HEIGHT = 12_000
MAX_PIXELS = 8_000_000
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


class TicketError(ValueError):
    """The input cannot be printed faithfully on the selected paper."""


def _visible(value: str) -> str:
    if not value.strip():
        raise TicketError("El texto no puede estar vacío.")
    if _CONTROLS.search(value):
        raise TicketError("El texto contiene caracteres de control no permitidos.")
    return unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))


def _single_line(value: str) -> str:
    if "\n" in value or "\t" in value:
        raise TicketError("Se esperaba una sola línea sin tabuladores.")
    return value


_Text = Annotated[str, AfterValidator(_visible)]
_SingleLine = Annotated[_Text, AfterValidator(_single_line)]
_Amount = Annotated[_SingleLine, Field(max_length=48)]


class _Item(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    label: _Text = Field(max_length=256)
    qty: _SingleLine = Field(default="1", max_length=16)
    amount: _Amount

    @field_validator("qty", mode="before")
    @classmethod
    def _quantity(cls, value: object) -> str:
        if type(value) is int and 0 < value < 10**16:
            return str(value)
        if isinstance(value, str):
            return value
        raise TicketError("Usa un entero positivo o texto ya formateado.")


class _Ticket(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    title: _Text = Field(max_length=120)
    items: list[_Item] = Field(min_length=1, max_length=100)
    total: _Amount
    footer: Annotated[_Text, Field(max_length=512)] | None = None
    qr: str | None = None


def _validate_ticket(content: dict) -> _Ticket:
    try:
        return _Ticket.model_validate(content)
    except ValidationError as exc:
        # Report the field without echoing the customer's data.
        error = exc.errors(include_input=False, include_url=False)[0]
        field = "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in error["loc"]
        ).lstrip(".") or "content"
        kind = error["type"]
        context = error.get("ctx", {})
        if kind == "value_error":
            reason = str(context["error"])
        elif kind in {"string_too_long", "too_long"} and field != "items":
            reason = f"Admite hasta {context['max_length']} caracteres."
        elif field == "items":
            reason = "Incluye una lista de 1 a 100 artículos."
        else:
            reason = {
                "missing": "Falta este campo obligatorio.",
                "extra_forbidden": "Campo desconocido.",
                "model_type": "Se esperaba un objeto JSON.",
            }.get(kind, "Se esperaba texto.")
        raise TicketError(f"{reason.rstrip('.')} (campo {field}).") from None


class _Font:
    """Cache glyphs per job to avoid repeatedly rasterizing the same characters."""

    def __init__(self, size: int, face: str = "NotoSans-Regular") -> None:
        # Integer advances keep columns aligned on Windows and Linux alike.
        # Do not let a machine-wide font hide a missing packaged typeface.
        path = (ASSETS_DIR / f"{face}.ttf").resolve(strict=True)
        self.font = ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
        self.height = sum(self.font.getmetrics())
        self._cache: dict[str, tuple[int, int, int, Image.Image | None]] = {}

    def glyph(self, char: str) -> tuple[int, int, int, Image.Image | None]:
        if char not in self._cache:
            if len(self._cache) >= 512:
                self._cache.clear()
            mask, (x, y) = self.font.getmask2(char, mode="L")
            tile = Image.frombytes("L", mask.size, bytes(mask)) if all(mask.size) else None
            self._cache[char] = int(self.font.getlength(char)), x, y, tile
        return self._cache[char]

    def width(self, text: str) -> int:
        return sum(self.glyph(char)[0] for char in text)

    def draw(self, strip: Image.Image, text: str, x: int, align: str) -> None:
        if align == "center":
            x -= (self.width(text) + 1) // 2
        elif align == "right":
            x -= self.width(text)
        for char in text:
            advance, dx, dy, mask = self.glyph(char)
            if mask is not None:
                strip.paste(0, (x + dx, dy), mask)
            x += advance


def _wrap(text: str, font: _Font, pixels: int) -> Iterator[str]:
    """Keep every character, splitting long words only when necessary."""
    for paragraph in text.expandtabs(4).split("\n"):
        if not paragraph:
            yield ""
        start = 0
        while start < len(paragraph):
            end, remaining = start, pixels
            while end < len(paragraph):
                remaining -= font.glyph(paragraph[end])[0]
                if remaining < 0:
                    break
                end += 1
            if end == start:
                raise TicketError("El texto no cabe en el ancho de papel configurado.")
            if end < len(paragraph) and paragraph[end] != " ":
                space = paragraph.rfind(" ", start + 1, end)
                if space != -1:
                    end = space + 1
            yield paragraph[start:end]
            start = end


class _Paper:
    """Assemble short grayscale strips and enforce the budget before allocation."""

    def __init__(self, width: int, minimum: int = 64) -> None:
        if type(width) is not int or not minimum <= width <= 2048:
            raise TicketError(f"El ancho debe estar entre {minimum} y 2048 puntos.")
        self.width = width
        self.height = 0
        self.limit = min(MAX_HEIGHT, MAX_PIXELS // width)
        self.strips: list[tuple[int, int, Image.Image]] = []

    def advance(self, height: int) -> None:
        self.height += height
        if self.height > self.limit:
            raise TicketError(f"El trabajo supera el máximo de {self.limit} puntos de alto.")

    def append(self, strip: Image.Image, x: int = 0) -> None:
        self.strips.append((x, self.height, strip))
        self.advance(strip.height)

    def row(self, font: _Font, *cells: tuple[str, int, str]) -> None:
        strip = Image.new("L", (self.width, font.height), 255)
        for text, x, align in cells:
            font.draw(strip, text, x, align)
        self.append(strip)

    def finish(self) -> Image.Image:
        page = Image.new("L", (self.width, self.height), 255)
        for x, y, strip in self.strips:
            page.paste(strip, (x, y))
        return page


def render_text(content: str, width: int) -> Image.Image:
    """Print preformatted text literally, with 32 or 48 columns on common rolls."""
    if not isinstance(content, str) or len(content) > MAX_TEXT_LENGTH:
        raise TicketError(f"Se esperaba texto de hasta {MAX_TEXT_LENGTH} caracteres.")
    paper = _Paper(width)
    font = _Font(19, "NotoSansMono-Regular")
    columns = width // 12
    margin = (width - font.width("0") * columns) // 2
    paper.advance(8)
    for line in _visible(content).expandtabs(4).split("\n"):
        for offset in range(0, max(1, len(line)), columns):
            paper.row(font, (line[offset:offset + columns], margin, "left"))
    paper.advance(8)
    return paper.finish()


def render_paragraphs(text: str, width: int) -> Image.Image:
    """Lay out the simple paragraphs extracted by the existing HTML mode."""
    paper = _Paper(width)
    font = _Font(20)
    paper.advance(10)
    for paragraph in text.splitlines():
        words = " ".join(paragraph.split())
        if words:
            for line in _wrap(unicodedata.normalize("NFC", words), font, width - 20):
                paper.row(font, (line, 10, "left"))
        # Preserve the legacy 36-dot paragraph spacing and 18-dot blank lines.
        paper.advance(8 if words else 18)
    paper.advance(max(10, 100 - paper.height))
    return paper.finish().convert("RGB")


def render_ticket(content: dict, width: int) -> Image.Image:
    """Render source-formatted quantities and amounts without doing arithmetic."""
    paper = _Paper(width, minimum=256)
    ticket = _validate_ticket(content)
    narrow = width < 480
    margin = 12 if narrow else 16
    right = width - margin
    inner = right - margin
    gap = 10 if narrow else 14
    title = _Font(28 if narrow else 32, "NotoSans-Bold")
    heading = _Font(15 if narrow else 17, "NotoSans-Bold")
    body = _Font(20 if narrow else 22)
    total = _Font(25 if narrow else 28, "NotoSans-Bold")

    def center(value: str, font: _Font) -> None:
        for line in _wrap(value, font, inner):
            paper.row(font, (line, width // 2, "center"))

    def rule(thickness: int) -> None:
        paper.advance(8)
        paper.append(Image.new("L", (inner, thickness), 0), margin)
        paper.advance(8)

    # Leave enough room for descriptions on narrow paper. Longer amounts are
    # printed intact on a dedicated line instead of shrinking or clipping them.
    qty_width = max(heading.width("CANT."), max(body.width(item.qty) for item in ticket.items))
    qty_width = min(inner // 4, qty_width)
    amount_limit = inner * 44 // 100
    amount_widths = [body.width(item.amount) for item in ticket.items]
    amount_width = max(
        [heading.width("IMPORTE")] + [w for w in amount_widths if w <= amount_limit]
    )
    qty_x = margin + qty_width // 2
    label_x = margin + qty_width + gap
    label_width = right - amount_width - gap - label_x

    paper.advance(14)
    center(ticket.title, title)
    rule(2)
    paper.row(
        heading,
        ("CANT.", qty_x, "center"),
        ("DETALLE", label_x, "left"),
        ("IMPORTE", right, "right"),
    )
    rule(1)
    for index, (item, amount_size) in enumerate(zip(ticket.items, amount_widths)):
        if amount_size > inner:
            raise TicketError(f"El importe de items[{index}].amount no cabe en el ancho del papel.")
        separate = amount_size > amount_limit
        available = right - label_x if separate else label_width
        quantities = _wrap(item.qty, body, qty_width)
        labels = _wrap(item.label, body, available)
        amount = "" if separate else item.amount
        for qty, label in zip_longest(quantities, labels, fillvalue=""):
            paper.row(
                body, (qty, qty_x, "center"), (label, label_x, "left"), (amount, right, "right")
            )
            amount = ""
        if separate:
            paper.row(body, (item.amount, right, "right"))
        paper.advance(5)

    rule(2)
    total_size = total.width(ticket.total)
    if total_size > inner:
        raise TicketError("El total no cabe en el ancho del papel.")
    if total_size + total.width("TOTAL") + gap > inner:
        paper.row(total, ("TOTAL", margin, "left"))
        paper.row(total, (ticket.total, right, "right"))
    else:
        paper.row(total, ("TOTAL", margin, "left"), (ticket.total, right, "right"))

    if ticket.qr is not None:
        from .codes import render_qr

        paper.advance(10)
        paper.append(render_qr(ticket.qr, width))
    if ticket.footer is not None:
        paper.advance(14)
        center(ticket.footer, body)
    paper.advance(14)
    return paper.finish()
