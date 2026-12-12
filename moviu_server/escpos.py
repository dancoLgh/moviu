"""Minimal helpers for ESC/POS encoding."""

from __future__ import annotations

import math
from typing import Iterable

from PIL import Image


def image_to_escpos(
    image: Image.Image,
    cut: bool = True,
    chunk_height: int = 64,
    gamma: float = 1.0,
    cut_margin_lines: int = 2,
) -> bytes:
    """Convert a Pillow image into ESC/POS raster bytes using intelligent chunking."""

    if not 0 <= cut_margin_lines <= 20:
        raise ValueError("cut_margin_lines debe estar entre 0 y 20")

    # Handle transparency: composite onto a white background to avoid black blobs
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        background = Image.new("RGBA", image.size, (255, 255, 255, 255))
        background.paste(image, mask=image.split()[-1])
        grayscale = background.convert("L")
    else:
        grayscale = image.convert("L")

    # Apply gamma correction if needed
    if gamma != 1.0:
        # O = 255 * (I/255)^(1/gamma)
        inv_gamma = 1.0 / gamma
        lut = [pow(i / 255.0, inv_gamma) * 255.0 for i in range(256)]
        grayscale = grayscale.point(lut)

    bw = grayscale.convert("1", dither=Image.Dither.NONE)
    width = bw.width
    height = bw.height
    width_bytes = math.ceil(width / 8)
    # ESC/POS uses high bit first and a set bit for ink. Pillow's inverted
    # 1-bit packer also zeroes unused bits at the end of a partial byte.
    raster = bw.tobytes("raw", "1;I")

    payload = bytearray()
    payload.extend(b"\x1b@")  # Initialize printer

    # Split image into chunks to avoid printer buffer overflow
    for y_start in range(0, height, chunk_height):
        current_chunk_height = min(chunk_height, height - y_start)
        
        # GS v 0 m xL xH yL yH
        payload.extend(b"\x1dv0\x00")  # Mode 0 (Normal)
        payload.extend(bytes([width_bytes & 0xFF, (width_bytes >> 8) & 0xFF]))
        payload.extend(bytes([current_chunk_height & 0xFF, (current_chunk_height >> 8) & 0xFF]))

        start = y_start * width_bytes
        payload.extend(raster[start:start + current_chunk_height * width_bytes])
    
    if cut:
        payload.extend(b"\n" * cut_margin_lines)
        payload.extend(b"\x1dV0")  # Full cut
    
    return bytes(payload)


def ensure_bytes(data: Iterable[int] | bytes | bytearray | str) -> bytes:
    """Normalize different payload representations into bytes."""

    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    if isinstance(data, str):
        return data.encode("latin-1", errors="ignore")
    return bytes(data)
