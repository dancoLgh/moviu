import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageChops, ImageDraw, ImageFont

from moviu_server.html_renderer import html_to_image, html_to_plain_text, text_to_image
from moviu_server.resources import ASSETS_DIR
from moviu_server.tickets import (
    MAX_HEIGHT, MAX_TEXT_LENGTH, TicketError, _Font, render_text, render_ticket,
)


def example_ticket(**fields):
    content = {
        "title": "Café Ñandutí",
        "items": [{"label": "Chipa guasú", "qty": 2, "amount": "₲ 12.000"}],
        "total": "₲ 12.000",
    }
    return {**content, **fields}


class TextRenderingTests(unittest.TestCase):
    def test_packaged_typefaces_include_spanish_guarani_and_currency_symbols(self):
        for name in ("NotoSans-Regular", "NotoSans-Bold", "NotoSansMono-Regular"):
            font = ImageFont.truetype(ASSETS_DIR / f"{name}.ttf", 22)
            missing = bytes(font.getmask("\U0010ffff"))
            for char in "ÁÉÍÓÚáéíóúñÑüãẽĩõũỹ₲€":
                with self.subTest(font=name, char=char):
                    mask = bytes(font.getmask(char))
                    self.assertTrue(any(mask))
                    self.assertNotEqual(mask, missing)
        self.assertIn(
            "SIL OPEN FONT LICENSE", (ASSETS_DIR / "Noto-LICENSE.txt").read_text(encoding="utf-8")
        )

    def test_literal_text_keeps_spaces_slashes_markup_and_line_breaks(self):
        lines = [r"  <b>Ñandutí</b>   \x1b@", "", r"A   B   ₲ 12.000\n", ""]
        actual = render_text("\r\n".join(lines), 384)
        font = ImageFont.truetype(
            ASSETS_DIR / "NotoSansMono-Regular.ttf", 19, layout_engine=ImageFont.Layout.BASIC
        )
        height = sum(font.getmetrics())
        expected = Image.new("L", (384, 16 + height * len(lines)), 255)
        draw = ImageDraw.Draw(expected)
        margin = (384 - int(font.getlength("0")) * 32) // 2
        for n, line in enumerate(lines):
            draw.text((margin, 8 + n * height), line, fill=0, font=font)
        self.assertEqual(actual, expected)
        self.assertEqual(render_text("A\tB", 384), render_text("A   B", 384))

    def test_wrapped_text_preserves_the_final_character_and_all_spaces(self):
        for width, count in ((384, 32), (576, 48)):
            with self.subTest(width=width):
                first = "Ñ" * count
                self.assertEqual(
                    render_text(first + "  ₲", width), render_text(first + "\n  ₲", width)
                )
                self.assertNotEqual(render_text(first + "Z", width), render_text(first, width))

    def test_empty_invalid_or_oversized_jobs_are_rejected(self):
        for bad in (None, [], 3, "", "  \t", "\x1b@", "a\0", "x" * (MAX_TEXT_LENGTH + 1)):
            with self.assertRaises(TicketError):
                render_text(bad, 384)
        with self.assertRaisesRegex(TicketError, "alto"):
            render_text("x\n" * 500, 384)
        with self.assertRaisesRegex(TicketError, "alto"):
            render_text("x\n" * 200, 2048)
        for width in (0, -1, 10**8):
            with self.assertRaisesRegex(TicketError, "ancho"):
                render_text("Prueba", width)

    def test_html_keeps_plain_text_fallback_and_spanish_glyphs(self):
        self.assertEqual(html_to_plain_text("<b>  </b>"), "(contenido vacío)")
        self.assertEqual(html_to_image(""), text_to_image("(contenido vacío)"))
        markup = "<p>¡Gracias, Ñandutí!</p><p>₲ 12.000</p>"
        self.assertEqual(html_to_image(markup), text_to_image("¡Gracias, Ñandutí!\n₲ 12.000"))
        self.assertNotEqual(html_to_image("ñ"), html_to_image("₲"))

    def test_long_html_paragraphs_and_unbroken_identifiers_wrap(self):
        for content in ("Código" * 1000, "<p>Prueba de impresión en Asunción</p>" * 100):
            result = html_to_image(content, 384)
            self.assertEqual(result.width, 384)
            self.assertGreater(result.height, 1000)
            self.assertLessEqual(result.height, MAX_HEIGHT)
        self.assertNotEqual(html_to_image("ABC" * 50 + "Z"), html_to_image("ABC" * 50 + "A"))
        receipt = html_to_image("<p>Ñandutí · ₲ 12.000</p>" * 280, 576)
        self.assertEqual(receipt.height, 20 + 36 * 280)


class StructuredTicketTests(unittest.TestCase):
    def test_both_roll_sizes_have_white_edges_and_an_optional_footer(self):
        for width in (384, 576):
            with self.subTest(width=width):
                compact = render_ticket(example_ticket(), width)
                full = render_ticket(example_ticket(footer="¡Muchas gracias!\nVolvé pronto."), width)
                self.assertEqual(full.width, width)
                self.assertGreater(full.height, compact.height)
                left, top, right, bottom = ImageChops.invert(full).getbbox()
                self.assertGreater(min(left, top, width - right, full.height - bottom), 0)

    def test_quantities_default_to_one_and_accept_formatted_text(self):
        item = {"label": "Yerba", "amount": "₲ 8.500"}
        default = render_ticket(example_ticket(items=[item]), 384)
        for qty in (1, "1"):
            self.assertEqual(default, render_ticket(example_ticket(items=[dict(item, qty=qty)]), 384))
        self.assertNotEqual(default, render_ticket(example_ticket(items=[dict(item, qty="½ kg")]), 384))

    def test_long_descriptions_and_amounts_are_kept_in_full_without_math_or_markup(self):
        label = "<b>Ñandutí</b>  " + "ABC123" * 30
        amount = "₲ 987.654.321.123.456"
        total = "₲ 1.000.000.000.000.000"
        item = {"label": label, "qty": "1,5 kg", "amount": amount}
        content = example_ticket(items=[item], total=total)
        rows = {}
        original = _Font.draw

        def record(font, strip, text, x, align):
            rows.setdefault(id(strip), []).append((text, align))
            original(font, strip, text, x, align)

        with patch.object(_Font, "draw", record):
            render_ticket(content, 384)

        left = "".join(t for cells in rows.values() for t, align in cells if align == "left")
        self.assertEqual(left, "DETALLE" + label + "TOTAL")
        self.assertIn([(amount, "right")], rows.values())
        self.assertIn([(total, "right")], rows.values())

    def test_qr_is_inserted_without_resampling_and_only_when_present(self):
        symbol = Image.new("L", (384, 80), 255)
        symbol.paste(0, (162, 10, 222, 70))
        qr = Mock(return_value=symbol)
        with patch.dict(sys.modules, {"moviu_server.codes": SimpleNamespace(render_qr=qr)}):
            original = render_ticket(example_ticket(), 384)
            qr.assert_not_called()
            result = render_ticket(example_ticket(qr="https://example.com/ñ"), 384)
        qr.assert_called_once_with("https://example.com/ñ", 384)
        self.assertGreater(result.height, original.height)
        tail = result.height - 14
        self.assertEqual(result.crop((0, tail - symbol.height, 384, tail)), symbol)

    def test_missing_fields_wrong_types_and_length_bounds_have_clear_errors(self):
        item = example_ticket()["items"][0]
        for bad, field in (
            ("{}", "content"),
            ({}, "title"),
            (example_ticket(title="  "), "title"),
            (example_ticket(title="X" * 121), "title"),
            (example_ticket(items=[]), "items"),
            (example_ticket(items=[item] * 101), "items"),
            (example_ticket(items=[{}]), "label"),
            (example_ticket(items=[dict(item, label="a" * 257)]), "label"),
            (example_ticket(items=[dict(item, qty=False)]), "qty"),
            (example_ticket(items=[dict(item, qty=0)]), "qty"),
            (example_ticket(items=[dict(item, qty=1.5)]), "qty"),
            (example_ticket(items=[dict(item, amount=400)]), "amount"),
            (example_ticket(items=[dict(item, amount="\n123")]), "amount"),
            (example_ticket(items=[dict(item, extra=True)]), "extra"),
            (example_ticket(total="1" * 49), "total"),
            (example_ticket(total=""), "total"),
            (example_ticket(total=12500), "total"),
            (example_ticket(footer="x" * 513), "footer"),
            (example_ticket(qr=[]), "qr"),
            (example_ticket(commands="\x1b@"), "commands"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(TicketError, field):
                render_ticket(bad, 384)

    def test_width_and_height_limits_prevent_clipping_or_unbounded_images(self):
        item = {"label": "A" * 250, "amount": "₲ 5.000"}
        with self.assertRaisesRegex(TicketError, "alto"):
            render_ticket(example_ticket(items=[item] * 100), 384)
        with self.assertRaisesRegex(TicketError, "total.*ancho"):
            render_ticket(example_ticket(total="9" * 45), 384)
        with self.assertRaisesRegex(TicketError, "amount.*ancho"):
            render_ticket(example_ticket(items=[dict(item, amount="9" * 45)]), 384)
        with self.assertRaisesRegex(TicketError, "ancho"):
            render_ticket(example_ticket(), 50)
