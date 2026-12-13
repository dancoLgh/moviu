import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from moviu_server.print_queue import JobState, QueueJob, QueueSnapshot, Service


class MainEntryPointTests(unittest.TestCase):
    def test_packaged_self_test_loads_ssl_runtime(self):
        self.assertEqual(main.packaged_self_test(), 0)

    @patch("moviu_server.print_queue.local_backend")
    def test_print_queue_probe_is_opt_in_and_verifies_the_expected_job(self, factory):
        backend = factory.return_value
        self.assertEqual(main.packaged_self_test(), 0)
        backend.read.assert_not_called()
        job = QueueJob("Caja", 17, "Prueba", "Caja", "hoy", JobState.WAITING)
        with patch.dict(os.environ, MOVIU_SELF_TEST_PRINTER="Caja", MOVIU_SELF_TEST_JOB="17"):
            backend.read.return_value = QueueSnapshot(Service.RUNNING, ("Caja",), (job,))
            self.assertEqual(main.packaged_self_test(), 0)
            backend.read.return_value = QueueSnapshot(Service.RUNNING, ("Caja",))
            self.assertEqual(main.packaged_self_test(), 4)

    def test_packaged_self_test_writes_requested_attestation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            marker = Path(temp_dir) / "self-test"
            environment = {
                "MOVIU_SELF_TEST_FILE": str(marker),
                "MOVIU_SELF_TEST_TOKEN": "expected-token",
            }
            with patch.dict(os.environ, environment):
                self.assertEqual(main.packaged_self_test(), 0)

            self.assertEqual(marker.read_text(encoding="ascii"), "expected-token")

    def test_missing_print_resources_prevent_update_attestation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            marker = Path(temp_dir) / "self-test"
            with patch.dict(os.environ, MOVIU_SELF_TEST_FILE=str(marker), MOVIU_SELF_TEST_TOKEN="ok"):
                with patch("moviu_server.tickets.ASSETS_DIR", Path(temp_dir)):
                    with self.assertRaises(OSError):
                        main.packaged_self_test()
            self.assertFalse(marker.exists())

    @patch("main.packaged_self_test", side_effect=ImportError("missing native module"))
    def test_self_test_exits_cleanly_when_runtime_import_fails(self, _self_test):
        with patch.object(main.sys, "argv", ["MoviuPrintServer", "--self-test"]):
            with self.assertRaises(SystemExit) as raised:
                main.main()

        self.assertEqual(raised.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
