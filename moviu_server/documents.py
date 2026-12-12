"""Decode print documents and rasterize them at the thermal printer's dot width.

The byte limits apply after decoding. Thermal print jobs have an additional
pixel budget for the entire roll, checked before rasterizing any PDF/SVG page.
"""

from __future__ import annotations

import base64
import io
import math
import re
import threading
from urllib.parse import unquote_to_bytes
import xml.etree.ElementTree as ET

from PIL import Image, ImageOps


MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_SVG_BYTES = 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000
MAX_PDF_PAGES = 100
MAX_THERMAL_WIDTH = 4096
MAX_THERMAL_HEIGHT = 32768
MAX_THERMAL_PIXELS = 16_000_000
MAX_SVG_ELEMENTS = 16384
MAX_SVG_DEPTH = 32

# FastAPI dispatches jobs on worker threads. All MuPDF operations, including
# those for a Windows printer, must share this lock until the document closes.
MUPDF_LOCK = threading.RLock()

# Limit Pillow to raster decoders. In particular, never invoke external programs
# such as Ghostscript to interpret a file sent as an image.
_IMAGE_FORMATS = (
    "PNG", "JPEG", "JPEG2000", "WEBP", "AVIF", "GIF", "TIFF", "BMP",
    "DIB", "ICO", "PCX", "PPM", "QOI", "TGA", "XBM", "XPM",
)
_WHITESPACE = str.maketrans("", "", " \t\n\v\f\r")


class DocumentError(ValueError):
    """Invalid or unsupported document received from a print client."""


def _decode(content: str, kind: str, limit: int) -> bytes:
    """Decode literal SVG, image hex, or base64, optionally in a data URI."""
    if not isinstance(content, str):
        raise DocumentError(f"El contenido de {kind} debe ser una cadena")
    # Bound whitespace and percent encoding as well as the decoded document.
    size_error = f"El archivo de {kind} supera el límite de {limit // (1024 * 1024)} MiB"
    if len(content) > (3 if kind == "SVG" else 2) * limit + 1024:
        raise DocumentError(size_error)
    text = content.strip()
    data_uri = text[:5].lower() == "data:"
    svg_literal = kind == "SVG" and text.lstrip("\ufeff \t\r\n").startswith("<")
    if data_uri:
        header, separator, text = text.partition(",")
        if not separator or len(header) > 512:
            raise DocumentError(f"URI de datos de {kind} inválida")
        mime, *params = header[5:].lower().split(";")
        valid_type = {
            "PDF": mime == "application/pdf",
            "SVG": mime == "image/svg+xml",
            "imagen": mime.startswith("image/"),
        }[kind]
        if not valid_type:
            raise DocumentError(f"El tipo de archivo no corresponde a {kind}")
        if "base64" not in params:
            if kind != "SVG":
                raise DocumentError(f"El archivo de {kind} debe estar codificado en base64")
            text = unquote_to_bytes(text).decode("utf-8-sig")
            svg_literal = True
    if svg_literal:
        data = text.encode("utf-8")
    else:
        compact = text.translate(_WHITESPACE)
        if kind == "imagen" and not data_uri and len(compact) % 2 == 0 and re.fullmatch(
            r"[0-9a-fA-F]+", compact
        ):
            if len(compact) > 2 * limit:
                raise DocumentError(size_error)
            data = bytes.fromhex(compact)
        else:
            if len(compact) > 4 * ((limit + 2) // 3):
                raise DocumentError(size_error)
            try:
                data = base64.b64decode(compact, validate=True)
            except ValueError as exc:
                raise DocumentError(f"Contenido de {kind} inválido para base64") from exc
    if not data:
        raise DocumentError(f"El contenido de {kind} está vacío")
    if len(data) > limit:
        raise DocumentError(size_error)
    return data


def decode_pdf_data(content: str) -> bytes:
    """Decode a PDF once, without invoking the renderer for native PDF printers."""
    data = _decode(content, "PDF", MAX_PDF_BYTES)
    # Native printing bypasses MuPDF. Permit a short transport preamble while
    # rejecting unrelated files even when their data URI claims to be PDF.
    if b"%PDF" not in data[:1024]:
        raise DocumentError("No se encontró la cabecera del PDF")
    return data


def _check_width(width: int) -> None:
    if not isinstance(width, int) or isinstance(width, bool) or not 1 <= width <= MAX_THERMAL_WIDTH:
        raise DocumentError(f"El ancho de impresión debe estar entre 1 y {MAX_THERMAL_WIDTH} puntos")


def _check_output(width: int, height: int) -> None:
    if not 1 <= height <= MAX_THERMAL_HEIGHT or width * height > MAX_THERMAL_PIXELS:
        raise DocumentError("El documento supera el tamaño de impresión térmica permitido")


def render_image(content: str, width: int) -> Image.Image:
    """Decode the first frame, honor EXIF and only shrink images wider than paper."""
    _check_width(width)
    raw = _decode(content, "imagen", MAX_IMAGE_BYTES)
    try:
        with Image.open(io.BytesIO(raw), formats=_IMAGE_FORMATS) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise DocumentError("La imagen supera el límite de 32 millones de píxeles")
            ImageOps.exif_transpose(source, in_place=True)
            out_width = min(width, source.width)
            out_height = max(1, round(source.height * out_width / source.width))
            _check_output(out_width, out_height)
            alpha = "A" in source.getbands() or "transparency" in source.info
            mode = "RGBA" if alpha else "RGB"
            if source.width > width:
                original = source if source.mode == mode else source.convert(mode)
                image = original.resize((out_width, out_height), Image.Resampling.LANCZOS)
            else:
                image = source.convert(mode)
            if alpha:
                paper = Image.new("RGB", image.size, "white")
                paper.paste(image, mask=image.getchannel("A"))
                return paper
            image.info.clear()
            return image
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError("Imagen inválida, dañada o de formato no compatible") from exc


def _render_pages(data: bytes, width: int, kind: str) -> Image.Image:
    """Scale each visible, rotated page separately, then stack without cropping."""
    _check_width(width)
    try:
        import fitz  # PyMuPDF

        with MUPDF_LOCK, fitz.open(stream=data, filetype=kind.lower()) as document:
            if kind == "PDF" and not document.is_pdf:
                raise DocumentError("El archivo no es un PDF")
            if document.needs_pass:
                raise DocumentError("El PDF está protegido con contraseña")
            if not 1 <= document.page_count <= MAX_PDF_PAGES:
                raise DocumentError(f"El documento debe tener entre 1 y {MAX_PDF_PAGES} páginas")

            pages = []
            total_height = 0
            for page in document:
                rect = page.rect
                if rect.is_empty or rect.is_infinite:
                    raise DocumentError("El documento tiene una página de tamaño inválido")
                zoom = width / rect.width
                if not math.isfinite(zoom) or not math.isfinite(rect.height * zoom):
                    raise DocumentError("El documento tiene una escala inválida")
                if rect.height * zoom > MAX_THERMAL_HEIGHT:
                    raise DocumentError("La página es demasiado alta para imprimir")
                matrix = fitz.Matrix(zoom, zoom)
                height = (rect * matrix).irect.height
                if height <= 0:
                    raise DocumentError("El documento tiene una página sin altura")
                total_height += height
                _check_output(width, total_height)
                pages.append((matrix, height))

            roll = Image.new("L", (width, total_height), 255)
            y = 0
            for page, (matrix, height) in zip(document, pages):
                pix = page.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY, alpha=False)
                image = Image.frombytes("L", (pix.width, pix.height), pix.samples_mv)
                if image.size != (width, height):
                    image = image.resize((width, height), Image.Resampling.LANCZOS)
                roll.paste(image, (0, y))
                y += height
                del image, pix
            return roll
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError(f"No se pudo leer o imprimir el archivo {kind}") from exc


def render_pdf(data: bytes, width: int) -> Image.Image:
    """Render decoded PDF bytes into a single grayscale thermal roll."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_PDF_BYTES:
        raise DocumentError("PDF vacío, inválido o demasiado grande")
    return _render_pages(data, width, "PDF")


_SVG_NS = "{http://www.w3.org/2000/svg}"
_SVG_ELEMENTS = {
    "svg", "g", "path", "rect", "line", "circle", "ellipse", "polyline",
    "polygon", "text", "tspan", "title", "desc",
}
_SVG_UNSAFE_VALUE = re.compile(
    r"(?:url|expression|image-set)\s*\(|(?:https?|data|file|ftp|javascript|vbscript):|@|\\|/\*",
    re.IGNORECASE,
)
_SVG_DIMENSION = re.compile(
    r"(\+?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?)(?:px|mm|cm|in|pt|pc|%)?"
)


def _svg_geometry(root: ET.Element) -> None:
    view_box = root.get("viewBox")
    if view_box is not None:
        try:
            values = [float(v) for v in re.split(r"[\s,]+", view_box.strip())]
        except ValueError as exc:
            raise DocumentError("El viewBox del SVG es inválido") from exc
        if len(values) != 4 or not all(abs(x) <= 10_000_000 for x in values) or min(values[2:]) <= 0:
            raise DocumentError("El viewBox del SVG es inválido")

    explicit_size = True
    for name in ("width", "height"):
        value = root.get(name, "").strip()
        if value:
            match = _SVG_DIMENSION.fullmatch(value)
            if not match or not 0 < float(match[1]) <= 10_000_000:
                raise DocumentError("El SVG tiene dimensiones inválidas")
        if not value or value.endswith("%"):
            explicit_size = False
    if not explicit_size:
        if not view_box:
            raise DocumentError("El SVG requiere viewBox o ancho y alto explícitos")
        # Relative dimensions have no enclosing web viewport on a thermal roll.
        root.attrib.pop("width", None)
        root.attrib.pop("height", None)


def _static_svg(raw: bytes) -> bytes:
    """Accept standalone vector art. Pass only a validated XML tree to MuPDF."""
    source = raw.decode("utf-8-sig").strip()
    if "\x00" in source:
        raise DocumentError("El SVG debe estar codificado en UTF-8")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", source, re.IGNORECASE):
        raise DocumentError("El SVG no admite DOCTYPE ni entidades XML")
    parser = ET.iterparse(io.StringIO(source), events=("start", "end", "pi"))
    count = depth = 0
    for event, element in parser:
        if event == "pi":
            raise DocumentError("El SVG no admite instrucciones de procesamiento")
        if event == "end":
            depth -= 1
            continue
        count += 1
        depth += 1
        if depth > MAX_SVG_DEPTH or count > MAX_SVG_ELEMENTS:
            raise DocumentError("El SVG es demasiado complejo")
        tag = element.tag.removeprefix(_SVG_NS)
        if tag not in _SVG_ELEMENTS or (tag == "svg") != (depth == 1):
            raise DocumentError("El archivo debe ser un SVG estático con formas o texto")
        element.tag = tag
        for attribute, value in element.attrib.items():
            if attribute == "{http://www.w3.org/XML/1998/namespace}space":
                continue
            if (
                attribute.startswith("{")
                or attribute.lower().startswith("on")
                or attribute.lower() in ("href", "src", "base")
                or _SVG_UNSAFE_VALUE.search(value)
            ):
                raise DocumentError("El SVG contiene eventos o referencias no permitidas")
    root = parser.root
    _svg_geometry(root)
    return ET.tostring(root, encoding="utf-8")


def render_svg(content: str, width: int) -> Image.Image:
    """Render standalone static SVG from UTF-8 text, base64 or an SVG data URI."""
    try:
        raw = _decode(content, "SVG", MAX_SVG_BYTES)
        data = _static_svg(raw)
    except (ET.ParseError, UnicodeError) as exc:
        raise DocumentError("SVG inválido. Usa XML en UTF-8") from exc
    return _render_pages(data, width, "SVG")
