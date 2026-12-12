"""In-memory tests for thermal document rendering, without a printer."""

import base64
from concurrent.futures import ThreadPoolExecutor
import io
import unittest
from unittest.mock import patch
from urllib.parse import quote

import fitz
from PIL import Image

from moviu_server import documents
from moviu_server.documents import (
    DocumentError,
    decode_pdf_data,
    render_image,
    render_pdf,
    render_svg,
)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def raster(image: Image.Image, fmt: str = "PNG", **options) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **options)
    return out.getvalue()


def pdf(*sizes: tuple[float, float]) -> bytes:
    with fitz.open() as doc:
        for i, (width, height) in enumerate(sizes):
            page = doc.new_page(width=width, height=height)
            if i % 2 == 0:
                page.draw_rect(page.rect, color=None, fill=(0, 0, 0))
        return doc.tobytes()


SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 120">'
    '<g transform="translate(10,10)"><rect width="60" height="30" style="fill:#000"/></g>'
    '<text x="4" y="80" font-size="14">Café</text></svg>'
)


class ImageTests(unittest.TestCase):
    def test_raster_formats_keep_smaller_images_at_native_size(self):
        for fmt in (
            "PNG", "JPEG", "WEBP", "AVIF", "GIF", "TIFF", "BMP", "JPEG2000",
            "DIB", "ICO", "PCX", "PPM", "QOI", "TGA", "XBM",
        ):
            with self.subTest(fmt=fmt):
                data = raster(Image.new("1" if fmt == "XBM" else "RGB", (32, 32), "black"), fmt)
                image = render_image(b64(data), 384)
                self.assertEqual(image.size, (32, 32))
                self.assertEqual(image.convert("L").getextrema(), (0, 0))

    def test_xpm_palette_on_black_and_white_paper(self):
        data = (
            b'/* XPM */\nstatic char *example[]={\n"4 2 2 1",\n'
            b'". c #000000",\n"+ c #ffffff",\n"++++",\n"...."\n};\n'
        )
        image = render_image(b64(data), 384)
        self.assertEqual(image.size, (4, 2))
        self.assertEqual(image.convert("L").tobytes(), b"\xff" * 4 + b"\x00" * 4)

    def test_transport_encodings_use_the_same_proportional_resize(self):
        raw = raster(Image.new("RGB", (800, 200), "black"))
        for content in (raw.hex(), b64(raw), f"data:image/png;base64,\n{b64(raw)}"):
            image = render_image(content, 384)
            self.assertEqual(image.size, (384, 96))
            self.assertEqual(image.getpixel((50, 50)), (0, 0, 0))
        line = raster(Image.new("L", (2000, 1)))
        self.assertEqual(render_image(b64(line), 384).size, (384, 1))

    def test_exif_orientation_is_applied_before_resizing(self):
        photo = Image.new("RGB", (150, 600), "white")
        exif = photo.getexif()
        exif[274] = 6
        raw = raster(photo, "JPEG", exif=exif)
        image = render_image(b64(raw), 384)
        self.assertEqual(image.size, (384, 96))
        self.assertNotIn(274, image.getexif())

    def test_transparency_is_composited_on_white_paper(self):
        for mode in ("RGBA", "LA", "P"):
            with self.subTest(mode=mode):
                logo = Image.new(mode, (10, 10))
                if mode == "P":
                    logo.putpalette([0, 0, 0, 0, 0, 0])
                    logo.info["transparency"] = 0
                    logo.putpixel((3, 4), 1)
                else:
                    logo.putpixel((3, 4), (0, 0, 0, 255) if mode == "RGBA" else (0, 255))
                image = render_image(b64(raster(logo)), 384)
                self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
                self.assertEqual(image.getpixel((3, 4)), (0, 0, 0))

    def test_only_first_gif_or_tiff_frame_is_printed(self):
        for fmt in ("GIF", "TIFF"):
            with self.subTest(fmt=fmt):
                first = Image.new("RGB", (12, 8), "black")
                second = Image.new("RGB", (12, 8), "white")
                raw = raster(first, fmt, save_all=True, append_images=[second])
                image = render_image(b64(raw), 384)
                self.assertEqual(image.size, (12, 8))
                self.assertEqual(image.getpixel((6, 4)), (0, 0, 0))

    def test_invalid_raster_raises_document_error(self):
        raw = raster(Image.new("RGB", (80, 50)))
        for value in (None, {}, "", "not base64!", b64(raw[:34]), b64(b"no image"), "data:image/png,"):
            with self.subTest(value=value), self.assertRaises(DocumentError):
                render_image(value, 576)

    def test_limits_before_loading_or_resizing(self):
        raw = raster(Image.new("RGB", (80, 50)))
        with patch.object(documents, "MAX_IMAGE_PIXELS", 100), patch.object(
            documents.ImageOps, "exif_transpose"
        ) as transpose:
            with self.assertRaises(DocumentError):
                render_image(b64(raw), 576)
            transpose.assert_not_called()
        with patch.object(documents, "MAX_IMAGE_BYTES", len(raw) - 1):
            for encoded in (raw.hex(), b64(raw)):
                with self.assertRaises(DocumentError):
                    render_image(encoded, 576)
        with patch.object(documents, "MAX_THERMAL_PIXELS", 100), self.assertRaises(DocumentError):
            render_image(b64(raw), 576)


class PdfTests(unittest.TestCase):
    def test_data_uri_and_base64_preserve_native_pdf_bytes_without_rendering(self):
        raw = pdf((144, 72))
        with patch.object(fitz, "open") as opened:
            self.assertEqual(decode_pdf_data("JVBERg=="), b"%PDF")
            preamble = b"Content-Type: application/pdf\r\n\r\n" + raw
            self.assertEqual(decode_pdf_data(b64(preamble)), preamble)
            self.assertEqual(decode_pdf_data(b64(raw)), raw)
            self.assertEqual(decode_pdf_data(f"data:application/pdf;base64,\n{b64(raw)}"), raw)
            opened.assert_not_called()
        with patch.object(documents, "MAX_PDF_BYTES", len(raw) - 1):
            with self.assertRaises(DocumentError):
                decode_pdf_data(b64(raw))
            with self.assertRaises(DocumentError):
                render_pdf(raw, 576)

    def test_invalid_transport_raises_document_error(self):
        for value in ("data:application/pdf,JVBERg==", "data:image/png;base64,JVBERg==", "?", "", 0):
            with self.subTest(value=value), self.assertRaises(DocumentError):
                decode_pdf_data(value)

    def test_png_is_rejected_even_when_its_mime_type_claims_to_be_pdf(self):
        content = b64(raster(Image.new("RGB", (20, 50))))
        with self.assertRaisesRegex(DocumentError, "cabecera"):
            decode_pdf_data(f"data:application/pdf;base64,{content}")

    def test_small_receipts_use_the_full_roll_width(self):
        for points, height, dots in ((164.4, 264, 384), (226.7, 380, 576)):
            with self.subTest(points=points):
                image = render_pdf(pdf((points, height)), dots)
                self.assertEqual(image.width, dots)
                self.assertAlmostEqual(image.height, dots * height / points, delta=1)
                self.assertEqual(image.mode, "L")

    def test_mixed_page_sizes_are_scaled_independently_in_order(self):
        roll = render_pdf(pdf((72, 96), (144, 48), (384, 20)), 384)
        self.assertEqual(roll.size, (384, 512 + 128 + 20))
        self.assertEqual(roll.getpixel((382, 510)), 0)
        self.assertEqual(roll.getpixel((382, 530)), 255)
        self.assertEqual(roll.getpixel((382, 650)), 0)

    def test_rotated_page_uses_its_visible_crop_box(self):
        with fitz.open() as doc:
            page = doc.new_page(width=300, height=500)
            page.set_cropbox(fitz.Rect(40, 80, 240, 450))
            page.set_rotation(90)
            raw = doc.tobytes()
        self.assertEqual(render_pdf(raw, 576).size, (576, 312))

    def test_corrupt_or_encrypted_document_is_rejected(self):
        with fitz.open() as doc:
            doc.new_page()
            protected = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="test")
        for value in (b"", b"%PDF-damaged", protected, raster(Image.new("RGB", (10, 10)))):
            with self.subTest(length=len(value)), self.assertRaises(DocumentError):
                render_pdf(value, 384)

    def test_pdf_limits_are_checked_before_the_first_page_is_rasterized(self):
        raw = pdf((384, 100), (384, 100))
        for constraint in (
            {"MAX_PDF_PAGES": 1},
            {"MAX_THERMAL_HEIGHT": 150},
            {"MAX_THERMAL_PIXELS": 384 * 150},
        ):
            with (
                self.subTest(constraint=constraint),
                patch.multiple(documents, **constraint),
                patch.object(fitz.Page, "get_pixmap") as render,
            ):
                with self.assertRaises(DocumentError):
                    render_pdf(raw, 384)
                render.assert_not_called()


class SvgTests(unittest.TestCase):
    def test_xml_base64_and_data_uris_produce_the_same_print(self):
        encoded = b64(SVG.encode())
        forms = [
            SVG,
            '<?xml version="1.0" encoding="UTF-8"?>' + SVG,
            encoded,
            f"data:image/svg+xml;base64,{encoded}",
            f"data:image/svg+xml;charset=utf-8,{quote(SVG)}",
        ]
        renders = [render_svg(content, 576) for content in forms]
        self.assertEqual(renders[0].size, (576, 864))
        self.assertEqual(renders[0].getpixel((0, 0)), 255)
        self.assertEqual(renders[0].getpixel((100, 100)), 0)
        for image in renders[1:]:
            self.assertEqual(image.tobytes(), renders[0].tobytes())

    def test_physical_units_and_relative_viewbox(self):
        for svg in (
            '<svg width="80mm" height="40mm"><path d="M0,0 L8,8"/></svg>',
            '<svg width="100%" height="100%" viewBox="0 0 80 40"><path d="M0,0 L8,8"/></svg>',
        ):
            with self.subTest(svg=svg):
                self.assertEqual(render_svg(svg, 384).size, (384, 192))

    def test_unsafe_or_unsupported_markup_is_rejected_before_mupdf(self):
        invalid = [
            "<!DOCTYPE svg>" + SVG,
            "<!ENTITY label 'test'>" + SVG,
            '<?xml-stylesheet href="other.css"?>' + SVG,
            '<svg width="10" height="10" onload="handler()"/>',
            '<svg width="10" height="10" xml:base="file:///"/>',
            '<svg width="10" height="10"><script/></svg>',
            '<svg width="10" height="10"><image href="https://example.com/logo.png"/></svg>',
            '<svg width="10" height="10"><use href="#logo"/></svg>',
            '<svg width="10" height="10"><foreignObject/></svg>',
            '<svg width="10" height="10"><path fill="url(logo.svg)"/></svg>',
            '<svg width="10" height="10"><path style="fill:&#117;rl(logo.svg)"/></svg>',
            '<svg width="10" height="10"><style>@import "external.css"</style></svg>',
            '<svg width="10" height="10"><path href="logo.svg"/></svg>',
            '<svg width="10" height="10" xmlns:x="urn:x"><path x:href="logo.svg"/></svg>',
            b64(SVG.encode("utf-16-le")),
        ]
        with patch.object(fitz, "open") as opened:
            for content in invalid:
                with self.subTest(content=content[:50]), self.assertRaises(DocumentError):
                    render_svg(content, 384)
            opened.assert_not_called()

    def test_invalid_or_oversized_svg_raises_document_error(self):
        for value in (
            "not SVG", "<html/>", "<svg>", "<svg/>", '<svg viewBox="0 0 -1 10"/>',
            '<svg viewBox="0 0 nan 10"/>', '<svg width="0" height="10"/>',
            '<svg viewBox="0 0 1 5000"/>', "data:image/svg+xml,%FF", b64(b"\xff"),
            '<svg viewBox="0 0 10 10"><text>&#x110000;</text></svg>',
            '<svg viewBox="0 0 10 10"><text>\ud800</text></svg>',
        ):
            with self.subTest(value=value), self.assertRaises(DocumentError):
                render_svg(value, 576)
        for constraint in ({"MAX_SVG_DEPTH": 2}, {"MAX_SVG_ELEMENTS": 3}, {"MAX_SVG_BYTES": 20}):
            with self.subTest(constraint=constraint), patch.multiple(documents, **constraint):
                with self.assertRaises(DocumentError):
                    render_svg(SVG, 576)

    def test_shared_pdf_and_svg_renderer_is_consistent_under_concurrent_jobs(self):
        doc = pdf((96, 48))

        def render(number: int):
            return (render_svg(SVG, 384) if number % 2 else render_pdf(doc, 384)).size

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(render, range(10))), [(384, 192), (384, 576)] * 5)

    def test_invalid_print_width_is_rejected(self):
        for width in (0, -2, True, 576.5, 4097):
            with self.subTest(width=width), self.assertRaises(DocumentError):
                render_svg(SVG, width)


if __name__ == "__main__":
    unittest.main()
