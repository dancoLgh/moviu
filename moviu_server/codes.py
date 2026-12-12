"""Generate scannable symbols locally, using integer printer dots per module."""

from __future__ import annotations

import re

import barcode
from PIL import Image, ImageDraw, ImageFont
import segno


class CodeError(ValueError):
    """Invalid data or a symbol that would be too dense for the roll."""


BARCODE_LENGTHS = {"ean13": 13, "ean8": 8, "upca": 12}
BARCODE_TYPES = ("code128", "code39", *BARCODE_LENGTHS)


def render_qr(content: str, width: int) -> Image.Image:
    """Return a full-width grayscale strip including the QR's four-module border."""
    if not isinstance(content, str) or not content.strip():
        raise CodeError("El QR requiere un texto o enlace")
    if len(content) > 1024 or len(content.encode("utf-8")) > 1024:
        raise CodeError("El QR admite hasta 1024 bytes de texto UTF-8")
    # Use standard QR rather than Micro QR for compatibility with phone cameras.
    qr = segno.make_qr(content, error="m", encoding="utf-8", eci=not content.isascii())
    side = qr.symbol_size(border=4)[0]
    scale = min(8, max(3, 256 // side), width // side)
    if scale < 3 or width > 4096:
        raise CodeError("El QR no cabe en el papel. Usa menos texto o un ancho mayor")
    pixels = bytes(0 if cell else 255 for row in qr.matrix_iter(border=4) for cell in row)
    matrix = Image.frombytes("L", (side, side), pixels)
    size = side * scale
    strip = Image.new("L", (width, size), 255)
    strip.paste(matrix.resize((size, size), Image.Resampling.NEAREST), ((width - size) // 2, 0))
    return strip


def _barcode_symbol(kind: str, value: str):
    if kind in BARCODE_LENGTHS:
        length = BARCODE_LENGTHS[kind]
        if not value.isascii() or not value.isdigit() or len(value) not in (length - 1, length):
            raise CodeError(f"{kind.upper()} requiere {length - 1} o {length} dígitos")
        # The library silently replaces a supplied check digit. Never print a
        # different product identifier when the caller provided a complete one.
        symbol = barcode.get(kind, value[:length - 1])
        if len(value) == length and symbol.get_fullcode() != value:
            raise CodeError(f"Dígito de control incorrecto para {kind.upper()}")
        return symbol
    if kind == "code39":
        if not re.fullmatch(r"[A-Z0-9 .$/+%-]+", value):
            raise CodeError("Code 39 admite mayúsculas sin acentos, números y los signos . $ / + % -")
        return barcode.Code39(value, add_checksum=False)
    if not value.isascii() or not value.isprintable():
        raise CodeError("Code 128 requiere caracteres ASCII imprimibles")
    return barcode.Code128(value)


def render_barcode(content: dict, width: int) -> Image.Image:
    """Render a linear barcode and its exact human-readable value."""
    if not isinstance(content, dict) or set(content) != {"type", "value"}:
        raise CodeError("El código de barras requiere un objeto con type y value")
    kind, value = content["type"], content["value"]
    if not isinstance(kind, str) or kind.lower() not in BARCODE_TYPES:
        raise CodeError("Tipo de código no admitido. Usa " + ", ".join(BARCODE_TYPES))
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise CodeError("El valor del código debe ser un texto de 1 a 80 caracteres")
    symbol = _barcode_symbol(kind.lower(), value)
    bars = symbol.build()[0]
    label = symbol.get_fullcode()
    # Leave at least 12 clear modules on both sides. Never crop or blur bars.
    scale = min(4, width // (len(bars) + 24))
    if scale < 2 or width > 4096:
        raise CodeError("El código de barras no cabe en el papel. Acorta el valor o usa un ancho mayor")
    strip = Image.new("L", (width, 144), 255)
    line = Image.frombytes("L", (len(bars), 1), bytes(0 if bit == "1" else 255 for bit in bars))
    size = len(bars) * scale
    strip.paste(line.resize((size, 96), Image.Resampling.NEAREST), ((width - size) // 2, 10))
    draw = ImageDraw.Draw(strip)
    font = ImageFont.load_default(size=20)
    draw.text((width // 2, 114), label, fill=0, font=font, anchor="mt")
    return strip
