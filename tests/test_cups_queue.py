from contextlib import nullcontext
from dataclasses import replace
import subprocess
import unittest
from unittest.mock import Mock, patch

from moviu_server import cups_queue as cups
from moviu_server.print_queue import JobState, QueueError, QueueJob, QueueSnapshot, Service


class CupsQueueTests(unittest.TestCase):
    def test_native_states_do_not_classify_held_or_paused_jobs_as_errors(self):
        self.assertEqual(cups._job_state(3, ""), JobState.WAITING)
        self.assertEqual(cups._job_state(4, ""), JobState.HELD)
        self.assertEqual(cups._job_state(5, ""), JobState.PRINTING)
        self.assertEqual(cups._job_state(6, ""), JobState.ERROR)
        for state, reasons, expected in (
            (b"5", b"paused", "Impresora en pausa"),
            (b"3", b"offline-report", "Sin conexión"),
            (b"4", b"media-empty-warning", "Sin papel"),
            (b"5", b"media-jam-error", "Papel atascado"),
        ):
            problem = cups._printer_problem(state, reasons)
            self.assertEqual(problem, expected)
            self.assertFalse(cups._job_state(6, problem) == JobState.ERROR)

    @patch("moviu_server.cups_queue._restart_command", return_value=[])
    @patch("moviu_server.cups_queue._load_cups", side_effect=OSError("no libcups"))
    def test_no_dependency_on_cups_for_direct_printing(self, *_):
        snapshot = cups.CupsQueue().read()
        self.assertEqual(snapshot.service, Service.UNAVAILABLE)
        self.assertFalse(snapshot.can_restart)
        self.assertIn("Instala CUPS", snapshot.detail)

    @patch("moviu_server.cups_queue._load_cups")
    @patch("moviu_server.cups_queue._restart_command", return_value=["/usr/bin/systemctl", "restart", "cups.service"])
    @patch.dict("os.environ", CUPS_SERVER="remote.example.invalid")
    def test_connection_is_always_local_and_cannot_restart_private_servers(self, _command, load):
        api = load.return_value
        api.httpConnect2.return_value = None
        result = cups.CupsQueue().read()
        self.assertEqual(result.service, Service.STOPPED)
        self.assertIn(api.httpConnect2.call_args.args[0], (b"127.0.0.1", b"/run/cups/cups.sock", b"/var/run/cups/cups.sock"))
        with self.assertRaises(QueueError):
            cups.CupsQueue("/private.sock").restart()

    @patch("moviu_server.cups_queue._load_cups")
    def test_permissions_are_not_shown_as_an_empty_queue(self, load):
        api = load.return_value
        api.cupsGetDests2.return_value = 0
        api.cupsLastError.return_value = 0x403
        snapshot = cups.CupsQueue("/private.sock").read()
        self.assertEqual(snapshot.service, Service.UNAVAILABLE)
        self.assertIn("permiso", snapshot.detail)
        api.cupsFreeDests.assert_called_once()
        api.httpClose.assert_called_once()

    @patch("moviu_server.cups_queue._read_queues")
    def test_cups_cancel_revalidates_error_and_exact_identity(self, read):
        api = Mock()
        api.cupsCancelJob2.return_value = 0
        backend = cups.CupsQueue()
        failed = QueueJob("Caja", 12, "Ticket", "Caja", "10", JobState.ERROR)
        next_job = replace(failed, number=13)
        recovered = replace(failed, number=14)
        replaced = replace(failed, number=15)
        read.return_value = QueueSnapshot(Service.RUNNING, ("Caja",), (
            failed, next_job, replace(recovered, state=JobState.PRINTING), replace(replaced, submitted="later"),
        ))
        with patch.object(backend, "_connection", return_value=nullcontext((api, 22))):
            backend.cancel((failed, recovered, replaced), True)
            api.cupsCancelJob2.assert_called_once_with(22, b"Caja", 12, 0)
            api.cupsCancelJob2.return_value = 0x1000
            with self.assertRaisesRegex(QueueError, "permisos"):
                backend.cancel((failed,), False)

    @patch("moviu_server.cups_queue.subprocess.run")
    @patch("moviu_server.cups_queue._restart_command", return_value=["/usr/bin/systemctl", "restart", "cups.service"])
    def test_restart_only_launches_a_fixed_command_and_handles_denial(self, command, run):
        backend = cups.CupsQueue()
        backend.restart()
        self.assertEqual(run.call_args.args[0], command.return_value)
        self.assertTrue(run.call_args.kwargs["check"])
        run.side_effect = subprocess.CalledProcessError(1, command.return_value)
        with self.assertRaisesRegex(QueueError, "administrador"):
            backend.restart()
