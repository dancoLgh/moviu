from dataclasses import replace
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from moviu_server import windows_queue as win
from moviu_server.print_queue import JobState, QueueError, Service


def info(job_id, flags=0):
    return dict(Status=flags, JobId=job_id, pDocument="Documento privado", pUserName="Lucía", Submitted="now")


def denied():
    exc = win.Win32Error(5, "Winspool", "Access denied")
    exc.winerror = 5
    return exc


class WindowsQueueTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock(PRINTER_ENUM_LOCAL=2, JOB_CONTROL_DELETE=5)
        self.api.OpenPrinter.side_effect = lambda name: name
        self.api.GetPrinter.return_value = {"Status": 0}
        self.api.EnumPrinters.return_value = [
            {"pPrinterName": "Oficina"}, {"pPrinterName": "Caja"}, {"pPrinterName": r"\\Servidor\Remota"},
        ]
        self.api.EnumJobs.return_value = ()
        self.scm = Mock(SC_MANAGER_CONNECT=1, SERVICE_QUERY_STATUS=4, SERVICE_STOPPED=1)
        self.scm.QueryServiceStatus.return_value = (0, 4)
        for name, value in (("win32print", self.api), ("win32service", self.scm)):
            patcher = patch.object(win, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_job_flags_classify_real_errors_and_protect_recoverable_jobs(self):
        for flag, expected in (
            (0, JobState.WAITING), (2, JobState.ERROR), (16, JobState.PRINTING),
            (2 | 1, JobState.PAUSED), (2 | 4, JobState.DELETING), (2 | 32, JobState.OFFLINE),
            (2 | 64, JobState.PAPER), (2 | 1024, JobState.ATTENTION), (512, JobState.ATTENTION),
        ):
            with self.subTest(flag=flag):
                job = win._job("Caja", info(77, flag))
                self.assertEqual(job.state, expected)
                self.assertEqual(job.eligible(True), flag == 2)
        for flag in (128, 256, 4096):
            self.assertIsNone(win._job("Caja", info(77, 2 | flag)))
        self.assertEqual(win._printer_problem(8), "Papel atascado")
        self.assertEqual(win._printer_problem(16), "Sin papel")
        self.assertEqual(win._printer_problem(128), "Sin conexión")

    def test_stopped_service_does_not_open_printers_and_releases_handles(self):
        self.scm.QueryServiceStatus.return_value = (0, 1)
        result = win._read()
        self.assertEqual(result.service, Service.STOPPED)
        self.assertTrue(result.can_restart)
        self.api.EnumPrinters.assert_not_called()
        self.assertEqual(self.scm.CloseServiceHandle.call_count, 2)

    def test_local_queues_paginate_and_handle_access_denied_per_printer(self):
        self.api.GetPrinter.side_effect = [{"Status": 1}, denied()]
        self.api.EnumJobs.side_effect = [
            [info(i) for i in range(1, 257)], [info(257, 2), info(258, 128)],
        ]
        result = win._read()
        self.api.EnumPrinters.assert_called_once_with(2, None, 4)
        self.assertEqual(result.printers, ("Caja", "Oficina"))
        self.assertEqual(len(result.jobs), 257)
        self.assertEqual(self.api.EnumJobs.call_args_list, [call("Caja", 0, 256, 1), call("Caja", 256, 256, 1)])
        self.assertEqual(self.api.ClosePrinter.call_count, 2)
        self.assertIn("pausa", result.problems["Caja"])
        self.assertIn("permiso", result.problems["Oficina"])
        self.assertTrue(result.detail)

    def test_recheck_reused_ids_and_change_of_state_before_delete(self):
        original = win._job("Caja", info(17, 2))
        jobs = tuple(replace(original, number=n) for n in range(17, 23))
        self.api.GetJob.side_effect = [
            info(17), dict(info(18, 2), pDocument="Nuevo"),
            dict(info(19, 2), pUserName="Juan"), dict(info(20, 2), Submitted="later"),
            info(21, 2), info(22, 4),
        ]
        win._cancel(jobs, True)
        self.api.SetJob.assert_called_once_with("Caja", 21, 0, None, 5)
        self.api.ClosePrinter.assert_called_once_with("Caja")
        self.assertNotIn("privado", repr(original))

    def test_partial_access_denial_does_not_hide_other_queues(self):
        self.api.GetJob.side_effect = [denied(), info(9)]
        jobs = (win._job("Caja", info(8)), win._job("Oficina", info(9)))
        with self.assertRaisesRegex(QueueError, "permisos"):
            win._cancel(jobs, False)
        self.api.SetJob.assert_called_once_with("Oficina", 9, 0, None, 5)
        self.assertEqual(self.api.ClosePrinter.call_count, 2)

    def test_real_spawn_and_pipe_round_trip_without_touching_printers(self):
        self.assertIsNone(win._spooler_call(jobs=()))

    def test_hung_spooler_is_terminated_and_restart_remains_available(self):
        with patch.object(win, "get_context") as factory:
            context = factory.return_value
            receive, send = context.Pipe.return_value = (Mock(), Mock())
            receive.__enter__ = send.__enter__ = Mock()
            receive.__exit__ = send.__exit__ = Mock(return_value=False)
            child = context.Process.return_value
            receive.poll.return_value = False
            snapshot = win.WindowsQueue().read()
            self.assertEqual(snapshot.service, Service.UNREACHABLE)
            self.assertTrue(snapshot.can_restart)
            child.terminate.assert_called_once()
            child.close.assert_called_once()
            send.close.assert_called_once()

    @patch("moviu_server.windows_queue.subprocess.run")
    def test_restart_elevates_only_fixed_service_command_and_reports_denial(self, run):
        admin = Mock(return_value=False)
        with (
            patch.object(win, "win32api", Mock(GetSystemDirectory=lambda: "system32"), create=True),
            patch.object(win.ctypes, "windll", SimpleNamespace(shell32=SimpleNamespace(IsUserAnAdmin=admin)), create=True),
            patch.object(win.subprocess, "CREATE_NO_WINDOW", 0, create=True),
        ):
            win.WindowsQueue().restart()
            command = run.call_args.args[0]
            self.assertIn("RunAs", command[-1])
            self.assertIn("Restart-Service -Name Spooler", command[-1])
            self.assertNotIn("Documento", str(command))
            self.assertTrue(run.call_args.kwargs["check"])
            admin.return_value = True
            run.side_effect = subprocess.CalledProcessError(1, command)
            with self.assertRaisesRegex(QueueError, "administrador"):
                win.WindowsQueue().restart()
            self.assertNotIn("RunAs", run.call_args.args[0][-1])
