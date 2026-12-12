"""Exercise the real print API and a loopback receiver without physical printers."""

import base64
from contextlib import ExitStack
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient
from PIL import Image

from moviu_server.config import AppConfig, VERSION
from moviu_server.server import create_api
from tests.test_codes import read_printed_symbol
from tests.test_documents import SVG, b64, pdf, raster
from tests.test_labels import SAMPLES


KEY = {"X-API-Key": "formats-test"}
URL = "https://dancolgh.github.io/moviu/"
TICKET = {
    "title": "Café Ñandutí",
    "items": [{"label": "Café con leche", "qty": 2, "amount": "₲ 24.000"}],
    "total": "₲ 24.000",
    "footer": "¡Gracias por tu compra!",
    "qr": URL,
}
BARCODE = {"type": "ean13", "value": "779123456789"}
ZPL = "^XA^FO50,50^FDMoviu^FS^XZ"


class PrintFormatTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch("moviu_server.printer.CONFIG_DIR", self.home))
        self.driver = self.stack.enter_context(patch("moviu_server.server.print_pdf_to_system_printer"))
        self.raw_pdf = self.stack.enter_context(patch("moviu_server.server.print_pdf_raw_to_printer"))
        self.queue = self.stack.enter_context(patch("moviu_server.printer.print_raw_to_system_printer"))
        self.api = self.client()

    def client(self, **kwargs):
        config = AppConfig(api_key=KEY["X-API-Key"], **kwargs)
        return self.stack.enter_context(TestClient(create_api(config), headers=KEY))

    def simulate(self, mode, content, *, client=None, **kwargs):
        response = (client or self.api).post(
            "/api/print", json={"mode": mode, "content": content, "simulate": True, **kwargs}
        )
        self.assertEqual(response.status_code, 200, response.text[:256])
        result = response.json()
        self.assertEqual(result["status"], "simulated")
        preview = result["preview"]
        self.assertEqual(preview["job_id"], result["job_id"])
        data = Path(preview["payload_path"]).read_bytes()
        self.assertEqual(len(data), result["bytes"])
        return data, preview

    def test_formats_agree_with_openapi_and_require_the_same_api_key_as_print(self):
        self.assertEqual(self.api.get("/api/formats", headers={"X-API-Key": "bad"}).status_code, 401)
        client = self.client(printer_width=384)
        result = client.get("/api/formats").json()
        self.assertEqual(result["version"], VERSION)
        self.assertEqual(result["width_dots"], 384)
        self.assertCountEqual(result["modes"], (
            "html", "text", "ticket", "qr", "barcode", "image", "svg", "pdf",
            "raw", "raw_text", "hybrid", "zpl", "tspl", "epl", "cpcl",
        ))
        self.assertCountEqual(result["barcode_types"], ("code128", "code39", "ean13", "ean8", "upca"))
        schema = client.get("/openapi.json").json()["components"]["schemas"]["PrintRequest"]
        self.assertEqual(result["modes"], schema["properties"]["mode"]["enum"])

    def test_raster_formats_match_roll_and_codes_scan_from_the_actual_print_stream(self):
        image = b64(raster(Image.new("RGBA", (768, 384), (0, 0, 0, 0))))
        cases = (
            ("text", r"Texto <b>literal</b> \x1B\n   ₲", None),
            ("html", "<p>Café ₲ 12.000</p>", None),
            ("image", "data:image/png;base64," + image, None),
            ("svg", SVG, None),
            ("pdf", b64(pdf((164, 328))), None),
            ("ticket", TICKET, URL),
            ("qr", URL, URL),
            ("barcode", BARCODE, "7791234567898"),
        )
        for width in (384, 576):
            api = self.client(printer_width=width)
            for mode, content, expected in cases:
                with self.subTest(mode=mode, width=width):
                    data, preview = self.simulate(mode, content, client=api)
                    self.assertTrue(data.startswith(b"\x1b@\x1dv0\x00"))
                    self.assertEqual(int.from_bytes(data[6:8], "little") * 8, width)
                    self.assertTrue(data.endswith(b"\n\n\x1dV0"))
                    with Image.open(io.BytesIO(base64.b64decode(preview["image_base64"]))) as img:
                        self.assertEqual(img.width, width)
                        if mode == "pdf":
                            self.assertEqual(img.height, width * 2)
                        if mode == "image":
                            self.assertEqual(img.convert("L").getextrema(), (255, 255))
                        else:
                            self.assertEqual(img.convert("L").getextrema()[0], 0)
                    if expected:
                        self.assertEqual(read_printed_symbol(data), expected)

    def test_label_commands_are_transmitted_without_thermal_prefix_or_cut(self):
        for mode, content in {"zpl": ZPL, **SAMPLES}.items():
            with self.subTest(mode=mode):
                expected = content + "\n"
                if mode != "zpl":
                    expected = expected.replace("\n", "\r\n")
                data, preview = self.simulate(mode, content, cut_margin_lines=9)
                self.assertEqual(data, expected.encode("latin-1"))
                self.assertEqual(preview["text"], expected)
                self.assertEqual(preview["encoding"], "latin-1")
                self.assertEqual(Path(preview["payload_path"]).with_suffix(".txt").read_bytes(), data)

    def test_legacy_modes_retain_bytes_and_accept_both_hybrid_representations(self):
        self.assertEqual(self.simulate("raw", "1B 40 0A")[0], b"\x1b@\n")
        self.assertEqual(self.simulate("raw_text", r"Moviu\n\x1b")[0], b"\x1bt\x09Moviu\n\x1b")
        content = {"image": b64(raster(Image.new("L", (8, 1)))), "commands": "1b6403"}
        expected = b"\x1b@\x1dv0\x00\x01\x00\x01\x00\xff\x1bd\x03"
        for payload in (content, json.dumps(content)):
            self.assertEqual(self.simulate("hybrid", payload)[0], expected)

    @patch("moviu_server.printer.socket.create_connection")
    def test_no_pdf_destination_bypasses_simulation(self, connect):
        original = pdf((164, 60))
        for global_simulation in (False, True):
            client = self.client(simulate_printer=global_simulation)
            for printer in ({"name": "Office"}, {"host": "127.0.0.1", "port": 9191}):
                for raw in (False, True):
                    with self.subTest(default=global_simulation, printer=printer, raw=raw):
                        args = {
                            "mode": "pdf", "content": "data:application/pdf;base64," + b64(original),
                            "raw_mode": raw, "printer": printer,
                        }
                        if not global_simulation:
                            args["simulate"] = True
                        result = client.post("/api/print", json=args).json()
                        self.assertEqual(result["status"], "simulated")
                        path = Path(result["preview"]["payload_path"])
                        if "name" in printer or raw:
                            self.assertEqual(path.suffix, ".pdf")
                            self.assertEqual(path.read_bytes(), original)
                        else:
                            self.assertTrue(path.read_bytes().startswith(b"\x1b@\x1dv0"))
        self.driver.assert_not_called()
        self.raw_pdf.assert_not_called()
        self.queue.assert_not_called()
        connect.assert_not_called()

    def test_named_pdf_simulation_validates_and_reports_the_same_paper_options_as_the_driver(self):
        job = {"mode": "pdf", "content": b64(pdf((148, 210))), "printer": {"name": "Office"}, "simulate": True}
        for invalid in (
            {"paper_width_mm": 89}, {"paper_size": "unrecognized"},
            {"paper_size": "A5", "paper_width_mm": 81, "paper_height_mm": 210},
        ):
            response = self.api.post("/api/print", json={**job, **invalid})
            self.assertEqual(response.status_code, 400)
        self.assertFalse((self.home / "simulated_jobs").exists())
        for options in (
            {"paper_size": "A5", "orientation": "landscape"},
            {"paper_width_mm": 148, "paper_height_mm": 210, "orientation": "portrait"},
        ):
            result = self.api.post("/api/print", json={**job, **options}).json()
            self.assertEqual({key: result[key] for key in options}, options)
            self.assertEqual(result["status"], "simulated")
            self.assertEqual(result["pages"], 1)
        self.driver.assert_not_called()

    def test_system_pdf_previews_detect_unreadable_or_oversized_pages_before_printing(self):
        with fitz.open() as doc:
            doc.new_page()
            protected = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="test")
        job = {"mode": "pdf", "printer": {"name": "Office"}, "simulate": True, "dpi": 600}
        for data in (b"%PDF broken", protected, pdf((72, 72), (3000, 3000))):
            response = self.api.post("/api/print", json={**job, "content": b64(data)})
            self.assertEqual(response.status_code, 400, response.text[:100])
        self.assertFalse((self.home / "simulated_jobs").exists())
        self.driver.assert_not_called()

    def test_default_usb_queue_and_explicit_pdf_override(self):
        api = self.client(usb_bridge_enabled=True, usb_bridge_printer="Counter", simulate_printer=True)
        self.queue.return_value = {"status": "sent"}
        self.raw_pdf.return_value = {"status": "sent"}
        for mode, content in (("ticket", TICKET), ("tspl", SAMPLES["tspl"]), ("pdf", b64(pdf((164, 82))))):
            with self.subTest(mode=mode):
                expected, _ = self.simulate(mode, content, client=api)
                response = api.post("/api/print", json={"mode": mode, "content": content, "simulate": False})
                self.assertEqual(response.json()["printer"], "Counter")
                self.assertEqual(self.queue.call_args.args, (expected, "Counter"))
        original = pdf((120, 120))
        response = api.post("/api/print", json={
            "mode": "pdf", "content": b64(original), "printer": {"name": "Office"},
            "raw_mode": True, "simulate": False,
        })
        self.assertEqual(response.status_code, 200)
        self.raw_pdf.assert_called_once_with(original, "Office")
        self.driver.assert_not_called()

    def test_tcp_target_overrides_usb_and_preserves_pdf_and_thermal_streams(self):
        api = self.client(usb_bridge_enabled=True, usb_bridge_printer="Counter")
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(4)
            host, port = listener.getsockname()
            printer = {"host": host, "port": port}
            cases = (("cpcl", SAMPLES["cpcl"]), ("pdf", b64(pdf((164, 82)))), ("barcode", BARCODE))
            for mode, content in cases:
                with self.subTest(mode=mode):
                    args = {"printer": printer, "raw_mode": mode == "pdf"}
                    expected, _ = self.simulate(mode, content, client=api, **args)
                    response = api.post("/api/print", json={"mode": mode, "content": content, **args})
                    self.assertEqual(response.json()["status"], "sent")
                    connection, _ = listener.accept()
                    with connection:
                        connection.settimeout(4)
                        data = b"".join(iter(lambda: connection.recv(4096), b""))
                    self.assertEqual(data, expected)
                    if mode == "barcode":
                        self.assertEqual(read_printed_symbol(data), "7791234567898")
                    if mode == "pdf":
                        self.assertEqual(response.json()["message"], f"PDF enviado directamente a {host}:{port}")
        self.queue.assert_not_called()

    @patch("moviu_server.printer.socket.create_connection")
    def test_invalid_jobs_do_not_emit_print_data(self, connect):
        cases = (
            ("ticket", "{}"), ("ticket", {"title": "Falta el total"}), ("text", "\x1b@"),
            ("barcode", {"type": "ean8", "value": "77912341"}), ("barcode", "234"),
            ("qr", "x" * 1025), ("qr", {}), ("svg", "<svg><script/></svg>"),
            ("tspl", "SIZE 60 mm,40 mm"), ("epl", "N\n"), ("cpcl", "PRINT"),
            ("html", {}), ("image", "broken"), ("pdf", b64(b"non-PDF")), ("hybrid", {}),
        )
        for mode, content in cases:
            with self.subTest(mode=mode):
                response = self.api.post("/api/print", json={"mode": mode, "content": content})
                self.assertEqual(response.status_code, 400, response.text[:128])
                self.assertTrue(response.json()["detail"])
        for mode, content in (("unknown", "x"), ("ticket", [1]), ("qr", None)):
            response = self.api.post("/api/print", json={"mode": mode, "content": content})
            self.assertEqual(response.status_code, 422)
        connect.assert_not_called()
        self.driver.assert_not_called()
        self.raw_pdf.assert_not_called()
        self.queue.assert_not_called()
        self.assertFalse((self.home / "simulated_jobs").exists())
