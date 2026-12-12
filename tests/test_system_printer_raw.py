"""Check Windows spooler writes without touching a printer."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from moviu_server import system_printer


class RawPrinterTests(unittest.TestCase):
    def test_partial_writes_resume_at_the_first_unwritten_byte(self):
        pdf = b"%PDF-1.7\n" + bytes(range(256)) * 513 + b"%%EOF"
        received = bytearray()
        spooler = Mock()
        handle = spooler.OpenPrinter.return_value

        def write(printer, chunk):
            self.assertIs(printer, handle)
            self.assertLessEqual(len(chunk), 65536)
            count = min(8191, len(chunk))
            received.extend(chunk[:count])
            return count

        spooler.WritePrinter.side_effect = write
        with patch.object(system_printer, "win32print", spooler):
            result = system_printer.print_pdf_raw_to_printer(pdf, "Office")

        self.assertEqual(bytes(received), pdf)
        self.assertEqual(result, {
            "status": "sent",
            "message": "PDF enviado directamente a Office",
            "printer": "Office",
            "bytes": len(pdf),
        })
        spooler.StartDocPrinter.assert_called_once_with(handle, 1, ("Moviu PDF Print", "", "RAW"))
        spooler.StartPagePrinter.assert_called_once_with(handle)
        spooler.EndPagePrinter.assert_called_once_with(handle)
        spooler.EndDocPrinter.assert_called_once_with(handle)
        spooler.AbortPrinter.assert_not_called()
        spooler.ClosePrinter.assert_called_once_with(handle)

    def test_invalid_write_counts_abort_the_incomplete_job(self):
        for count in (0, -1, 8):
            with self.subTest(count=count), patch.object(system_printer, "win32print", Mock()) as spooler:
                handle = spooler.OpenPrinter.return_value
                spooler.WritePrinter.side_effect = [2, count]
                with self.assertRaisesRegex(system_printer.SystemPrinterError, "offset 2/9"):
                    system_printer.print_pdf_raw_to_printer(b"%PDF-1.7\n", "Office")
                self.assertEqual(spooler.WritePrinter.call_count, 2)
                spooler.EndPagePrinter.assert_not_called()
                spooler.EndDocPrinter.assert_not_called()
                spooler.AbortPrinter.assert_called_once_with(handle)
                spooler.ClosePrinter.assert_called_once_with(handle)

    def test_spooler_error_preserves_the_original_failure_even_if_abort_fails(self):
        with patch.object(system_printer, "win32print", Mock()) as spooler:
            spooler.WritePrinter.side_effect = [2, OSError("offline")]
            spooler.AbortPrinter.side_effect = OSError("cannot cancel")
            with self.assertLogs(system_printer.logger), self.assertRaisesRegex(
                system_printer.SystemPrinterError, "offline"
            ):
                system_printer.print_pdf_raw_to_printer(b"%PDF-1.7\n", "Office")
            spooler.EndDocPrinter.assert_not_called()
            spooler.ClosePrinter.assert_called_once_with(spooler.OpenPrinter.return_value)

    def test_raw_printer_preserves_the_document_name_and_message(self):
        with patch.object(system_printer, "win32print", Mock()) as spooler:
            spooler.WritePrinter.return_value = 2
            result = system_printer.print_raw_to_system_printer(b"\x1b@", "USB", "Moviu Ticket")
            spooler.StartDocPrinter.assert_called_once_with(
                spooler.OpenPrinter.return_value, 1, ("Moviu Ticket", "", "RAW")
            )
            self.assertEqual(result, {
                "status": "sent", "bytes": 2, "printer": "USB",
                "message": "RAW enviado directamente a USB",
            })

    def test_non_windows_simulation_keeps_both_file_formats_and_responses(self):
        with (
            tempfile.TemporaryDirectory() as home,
            patch.object(Path, "home", return_value=Path(home)),
            patch.object(system_printer, "win32print", None),
        ):
            directory = Path(home) / ".moviu_printer" / "simulated_jobs"
            pdf_path = directory / "raw_pdf_job.pdf"
            raw_path = directory / "raw_print_job.bin"
            pdf = system_printer.print_pdf_raw_to_printer(b"%PDF", "Office")
            raw = system_printer.print_raw_to_system_printer(b"\x1b@", "USB")
            self.assertEqual(pdf_path.read_bytes(), b"%PDF")
            self.assertEqual(raw_path.read_bytes(), b"\x1b@")
            self.assertEqual(pdf, {
                "status": "simulated", "message": f"PDF guardado en {pdf_path}", "printer": "none",
            })
            self.assertEqual(raw, {
                "status": "simulated", "message": f"RAW guardado en {raw_path}",
                "printer": "none", "bytes": 2,
            })
