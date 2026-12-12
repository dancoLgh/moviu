"""Prepare text-only label jobs for a printer that speaks the selected language."""

from __future__ import annotations

import re


class LabelError(ValueError):
    """The label cannot be sent as a complete text job."""


_MAX_BYTES = 1024 * 1024
_MAX_LINES = 10_000
_MAX_COPIES = 1000
_ENCODINGS = {
    "ascii", "latin-1", "utf-8",
    "cp437", "cp850", "cp852", "cp858", "cp860", "cp863", "cp865", "cp866",
    "cp1250", "cp1251", "cp1252",
}
_ALIASES = {
    "latin1": "latin-1", "iso-8859-1": "latin-1", "iso8859-1": "latin-1",
    "utf8": "utf-8", "windows-1252": "cp1252",
}

# Check the framing of printable jobs, not the device-specific drawing grammar.
_COPIES = r"([0-9]{1,6})(?:[ \t]*,[ \t]*([0-9]{1,6}))?"
_TSPL_PRINT = re.compile(r"PRINT[ \t]+" + _COPIES)
_EPL_PRINT = re.compile(r"P[ \t]*" + _COPIES)
_CPCL_HEADER = re.compile(r"![ \t]*[0-9]{1,6}(?:[ \t]+[1-9][0-9]{0,5}){3}[ \t]+([0-9]{1,6})")
_BINARY_COMMANDS = {
    "tspl": re.compile(r"(?:BITMAP|DOWNLOAD)\b", re.IGNORECASE | re.ASCII),
    "epl": re.compile(r"G[WM]"),
    "cpcl": re.compile(r"(?:CG|C-GRAPHICS)\b", re.IGNORECASE | re.ASCII),
}


def _encoding(code_page: str | None) -> str:
    if code_page is None:
        return "latin-1"
    if not isinstance(code_page, str) or len(code_page) > 32:
        raise LabelError("La codificación de la etiqueta debe ser un nombre válido.")
    name = code_page.strip().lower().replace("_", "-")
    name = _ALIASES.get(name, name)
    if name not in _ENCODINGS:
        raise LabelError(
            "Codificación de etiqueta no admitida. "
            "Usa Latin-1, UTF-8, ASCII o una página de códigos compatible."
        )
    return name


def _validate_tspl_epl(mode: str, lines: list[str]) -> int:
    if mode == "tspl":
        clear, prefix, pattern = "CLS", "PRINT", _TSPL_PRINT
        expected = "Cada etiqueta TSPL requiere CLS y debe terminar con PRINT n o PRINT n,m."
    else:
        clear, prefix, pattern = "N", "P", _EPL_PRINT
        expected = "Cada etiqueta EPL requiere N y debe terminar con Pn o Pn,m."

    ready = False
    total = 0
    for line in lines:
        if line == clear:
            ready = True
        if line.startswith(prefix):
            match = pattern.fullmatch(line)
            if not ready or not match:
                raise LabelError(expected)
            copies = int(match[1]) * int(match[2] or "1")
            if copies == 0:
                raise LabelError("La cantidad de etiquetas debe ser mayor que cero.")
            total += copies
            ready = False
    if not pattern.fullmatch(lines[-1]):
        raise LabelError(expected)
    return total


def _validate_cpcl(lines: list[str]) -> int:
    total = 0
    in_label = False
    for line in lines:
        if not in_label:
            header = _CPCL_HEADER.fullmatch(line)
            if not header:
                raise LabelError(
                    "Cada etiqueta CPCL debe empezar con ! desplazamiento dpiX dpiY alto copias."
                )
            copies = int(header[1])
            if copies == 0:
                raise LabelError("La cantidad de etiquetas debe ser mayor que cero.")
            total += copies
            in_label = True
        elif line == "PRINT":
            in_label = False
        elif line.startswith("!"):
            raise LabelError("Falta PRINT antes de la siguiente etiqueta CPCL.")
    if in_label:
        raise LabelError("Cada etiqueta CPCL debe terminar con PRINT.")
    return total


def encode_label(mode: str, content: str, code_page: str | None = None) -> tuple[bytes, str]:
    """Encode complete labels, preserving field data and normalizing only line endings."""
    if mode not in ("tspl", "epl", "cpcl"):
        raise LabelError("El formato de etiqueta debe ser tspl, epl o cpcl.")
    if not isinstance(content, str):
        raise LabelError("La etiqueta debe ser texto. Para datos binarios usa el modo raw.")
    if len(content) > _MAX_BYTES:
        raise LabelError("El trabajo de etiquetas supera 1 MiB.")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", content):
        raise LabelError(
            "La etiqueta contiene caracteres de control. Para datos binarios usa el modo raw."
        )

    # A CRLF already in the job must never become CRCRLF. Backslashes are literal.
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    if not text.endswith("\n"):
        text += "\n"
    if text.count("\n") > _MAX_LINES:
        raise LabelError("El trabajo de etiquetas supera las 10000 líneas.")

    # Inspect trimmed copies only. Trailing spaces can be part of a barcode or text field.
    lines = [cmd for line in text.split("\n") if (cmd := line.strip(" \t"))]
    if not lines:
        raise LabelError("El contenido de la etiqueta está vacío.")
    if mode == "tspl":
        # Lowercase PRINT must count towards the same limit as uppercase PRINT.
        lines = [line.upper() if line.isascii() else line for line in lines]
    if any(_BINARY_COMMANDS[mode].match(line) for line in lines):
        raise LabelError("Para etiquetas con comandos binarios usa el modo raw.")
    total = _validate_cpcl(lines) if mode == "cpcl" else _validate_tspl_epl(mode, lines)
    if total > _MAX_COPIES:
        raise LabelError("El trabajo supera el límite de 1000 etiquetas.")

    encoding = _encoding(code_page)
    text = text.replace("\n", "\r\n")
    try:
        payload = text.encode(encoding, errors="strict")
    except UnicodeEncodeError as exc:
        raise LabelError(f"La etiqueta contiene caracteres incompatibles con {encoding}.") from exc
    if len(payload) > _MAX_BYTES:
        raise LabelError("El trabajo de etiquetas supera 1 MiB.")
    return payload, text
