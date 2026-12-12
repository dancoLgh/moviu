"""Utilities to transform HTML payloads into printable raster images."""

from __future__ import annotations

from bs4 import BeautifulSoup
from PIL import Image

from .tickets import render_paragraphs


DEFAULT_WIDTH = 576  # Typical ESC/POS printable width in pixels.


def html_to_plain_text(html: str) -> str:
    """Convert HTML into a simple plain text representation."""

    soup = BeautifulSoup(html, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    text = soup.get_text(separator="\n")
    normalized = "\n".join(line.strip() for line in text.splitlines())
    return normalized.strip() or "(contenido vacío)"


def text_to_image(text: str, width: int = DEFAULT_WIDTH) -> Image.Image:
    """Render text into a Pillow image that fits ESC/POS width."""

    return render_paragraphs(text, width)


def html_to_image(html: str, width: int = DEFAULT_WIDTH) -> Image.Image:
    """High-level helper that turns HTML into a raster image."""

    text = html_to_plain_text(html)
    return text_to_image(text, width=width)
