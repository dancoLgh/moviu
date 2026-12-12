import unittest

from PIL import Image
import zxingcpp

from moviu_server.codes import CodeError, render_barcode, render_qr
from moviu_server.escpos import image_to_escpos


def read_printed_symbol(payload: bytes) -> str:
    """Reconstruct the actual GS v 0 print strips and scan with a separate decoder."""
    assert payload.startswith(b"\x1b@")
    offset = 2
    rows = 0
    pixels = bytearray()
    while payload.startswith(b"\x1dv0\x00", offset):
        width_bytes = int.from_bytes(payload[offset + 4:offset + 6], "little")
        height = int.from_bytes(payload[offset + 6:offset + 8], "little")
        start = offset + 8
        offset = start + width_bytes * height
        pixels.extend(payload[start:offset])
        rows += height
    assert payload[offset:] == b"\n\n\x1dV0"
    image = Image.frombytes("1", (width_bytes * 8, rows), bytes(pixels), "raw", "1;I")
    result = zxingcpp.read_barcode(image.convert("L"))
    assert result and result.valid, "No se pudo leer el código impreso"
    return result.text


class CodeTests(unittest.TestCase):
    def test_qr_is_readable_after_thermal_conversion(self):
        for width in (384, 576):
            for value in ("https://dancolgh.github.io/moviu/", "Mañana ₲ 50.000", "00012345"):
                with self.subTest(width=width, value=value):
                    image = render_qr(value, width)
                    self.assertEqual(image.width, width)
                    self.assertEqual(read_printed_symbol(image_to_escpos(image, gamma=0.25)), value)

    def test_linear_codes_preserve_leading_zeroes_and_check_digits(self):
        examples = (
            ("code128", "MV-00045", "MV-00045"),
            ("code39", "CAJA-2", "CAJA-2"),
            ("ean13", "779123456789", "7791234567898"),
            ("ean13", "7791234567898", "7791234567898"),
            ("ean8", "7791234", "77912343"),
            ("ean8", "77912343", "77912343"),
            # ZXing reports UPC-A as EAN-13 with a leading zero.
            ("upca", "12345678901", "0123456789012"),
            ("upca", "123456789012", "0123456789012"),
        )
        for width in (384, 576):
            for kind, value, expected in examples:
                with self.subTest(width=width, kind=kind, value=value):
                    image = render_barcode({"type": kind, "value": value}, width)
                    self.assertEqual(image.width, width)
                    self.assertEqual(read_printed_symbol(image_to_escpos(image, gamma=0.25)), expected)

    def test_rejects_invalid_incorrect_or_overly_dense_symbols(self):
        for value in ("", "  ", "x" * 1025, "₲" * 350, None, {}):
            with self.subTest(value=str(value)[:10]), self.assertRaises(CodeError):
                render_qr(value, 384)
        with self.assertRaisesRegex(CodeError, "cabe"):
            render_qr("https://example.org/", 32)
        for data in (
            None, {}, "1234", {"type": "ean8", "value": 12345678},
            {"type": "upca", "value": "123456789017"},
            {"type": "ean8", "value": "77912341"},
            {"type": "ean13", "value": "7791234567890"},
            {"type": "ean13", "value": "12345678901234"},
            {"type": "ean8", "value": "123456X"},
            {"type": "code128", "value": "Mañana"},
            {"type": "code128", "value": "A" * 50},
            {"type": "code39", "value": "aBc"},
            {"type": "unknown", "value": "1234"},
        ):
            with self.subTest(data=data), self.assertRaises(CodeError):
                render_barcode(data, 384)
