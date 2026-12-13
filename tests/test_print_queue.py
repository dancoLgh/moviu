from dataclasses import replace
import sys
import unittest
from unittest.mock import Mock, call

from moviu_server.print_queue import (
    Action, JobState, QueueError, QueueJob, QueueSnapshot, Service, local_backend, maintain,
)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.failed = QueueJob("Caja", 15, "Ticket", "Sofía", "100", JobState.ERROR)
        self.next = replace(self.failed, number=16, state=JobState.WAITING)
        self.other = replace(self.failed, printer="Oficina")
        self.deleting = replace(self.failed, number=18, state=JobState.DELETING)
        self.before = QueueSnapshot(Service.RUNNING, ("Caja", "Oficina"),
                                    (self.failed, self.next, self.other, self.deleting), can_restart=True)
        self.backend = Mock()
        self.backend.read.return_value = replace(self.before, jobs=())

    def test_local_backend(self):
        self.assertEqual(local_backend().system, "Windows" if sys.platform == "win32" else "CUPS")

    def test_summary_and_scopes(self):
        self.assertEqual(self.before.summary(), "4 en cola · 2 con error")
        self.assertEqual(self.before.summary("Caja"), "3 en cola · 1 con error")
        self.assertEqual(self.before.targets(Action.ERRORS, None), (self.failed, self.other))
        self.assertEqual(self.before.targets(Action.ERRORS, "Caja"), (self.failed,))
        self.assertEqual(self.before.targets(Action.CLEAR, "Caja"), (self.failed, self.next))
        self.assertFalse(self.before.targets(Action.RESTART, None))
        self.assertIn("1 trabajo con error", self.before.confirmation(Action.ERRORS, "Caja", "Windows"))
        self.assertIn("todas las impresoras", self.before.confirmation(Action.REPAIR, "Caja", "Windows"))
        self.assertIn("no se puede deshacer", self.before.confirmation(Action.CLEAR, None, "CUPS"))
        self.assertNotIn("eliminar", self.before.confirmation(Action.RESTART, None, "CUPS"))

    def test_no_cancel_for_offline_empty_or_deleting_only_queue(self):
        for status in (Service.STOPPED, Service.UNAVAILABLE, Service.UNREACHABLE):
            disabled = replace(self.before, service=status)
            for action in (Action.CLEAR, Action.ERRORS, Action.REPAIR):
                with self.assertRaises(QueueError):
                    maintain(self.backend, disabled, action, None)
        for jobs in ((), (self.deleting,)):
            self.assertFalse(replace(self.before, jobs=jobs).allows(Action.CLEAR, None))
        self.assertFalse(replace(self.before, can_restart=False).allows(Action.REPAIR, None))
        self.assertFalse(self.backend.mock_calls)

    def test_combined_action_verifies_result_and_never_purges_new_jobs(self):
        arrival = replace(self.next, number=24)
        self.backend.read.return_value = replace(self.before, jobs=(self.other, arrival))
        result = maintain(self.backend, self.before, Action.REPAIR, "Caja")
        self.assertEqual(self.backend.mock_calls, [
            call.cancel((self.failed, self.next), False), call.restart(), call.read(),
        ])
        self.assertFalse(result.warning)
        self.assertIn("Servicio reiniciado", result.message)
        self.assertEqual(result.snapshot.visible("Caja"), (arrival,))
        self.assertNotIn("Ticket", result.message)

    def test_repair_allows_restart_when_a_job_is_stuck_deleting(self):
        before = replace(self.before, jobs=(self.deleting,))
        self.assertTrue(before.allows(Action.REPAIR, "Caja"))
        self.backend.read.return_value = before
        result = maintain(self.backend, before, Action.REPAIR, "Caja")
        self.assertTrue(result.warning)
        self.backend.restart.assert_called_once()

    def test_no_false_success_when_job_is_still_there_or_printer_was_removed(self):
        for after in (self.before, replace(self.before, printers=("Oficina",), jobs=()),
                      QueueSnapshot(Service.STOPPED), replace(self.before, detail="Incompleta", jobs=())):
            self.backend.read.return_value = after
            result = maintain(self.backend, self.before, Action.ERRORS, "Caja")
            self.assertTrue(result.warning)
            self.assertNotIn("ya no están", result.message)

    def test_recovered_job_is_preserved(self):
        self.backend.read.return_value = replace(self.before, jobs=(replace(self.failed, state=JobState.PRINTING),))
        result = maintain(self.backend, self.before, Action.ERRORS, "Caja")
        self.assertFalse(result.warning)
        self.assertIn("conservaron", result.message)

    def test_restart_without_deletion_works_for_stopped_service(self):
        result = maintain(self.backend, QueueSnapshot(Service.STOPPED, can_restart=True), Action.RESTART, None)
        self.assertEqual(self.backend.mock_calls, [call.restart(), call.read()])
        self.assertEqual(result.message, "Servicio iniciado.")

    def test_partial_success_and_denied_permissions(self):
        self.backend.cancel.side_effect = QueueError("Sin permiso")
        self.backend.read.return_value = self.before
        result = maintain(self.backend, self.before, Action.REPAIR, "Caja")
        self.assertTrue(result.warning)
        self.assertIn("Sin permiso", result.message)
        self.assertIn("Servicio reiniciado", result.message)
        self.backend.cancel.side_effect = None
        self.backend.restart.side_effect = QueueError("Reinicio cancelado")
        self.backend.read.return_value = replace(self.before, jobs=())
        result = maintain(self.backend, self.before, Action.REPAIR, None)
        self.assertTrue(result.warning)
        self.assertIn("Reinicio cancelado", result.message)
        self.assertIn("ya no están", result.message)
