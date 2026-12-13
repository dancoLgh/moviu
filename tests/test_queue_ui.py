from dataclasses import replace
import threading
import time
from unittest.mock import Mock, patch

from moviu_server.print_queue import Action, JobState, QueueJob, QueueSnapshot, Service
from tests.test_simple_mode import DesktopWindowTestCase


class QueueWindowTests(DesktopWindowTestCase):
    def setUp(self):
        self.jobs = (
            QueueJob("Caja", 20, "Factura", "A", "now", JobState.ERROR),
            QueueJob("Caja", 21, "Ticket", "B", "then", JobState.WAITING),
            QueueJob("Oficina", 7, "PDF", "A", "then", JobState.PAUSED),
        )
        self.initial = QueueSnapshot(Service.RUNNING, ("Caja", "Oficina"), self.jobs, can_restart=True)
        self.backend = Mock(system="Windows")
        self.backend.read.return_value = self.initial
        with patch("moviu_server.queue_ui.local_backend", return_value=self.backend):
            self.app = self.make_app("simple", "light")
        self.monitor = self.app.queue_monitor
        self.monitor._show(self.initial)

    def wait_for_refresh(self):
        end = time.monotonic() + 4
        while self.monitor._reading or self.monitor._working:
            self.app.root.update()
            if time.monotonic() > end:
                self.fail("Queue refresh did not finish")
            time.sleep(0.01)
        self.app.root.update()

    def test_modes_share_status_dialog_and_theme(self):
        (advanced, show_advanced), (simple, show_simple) = self.monitor.cards
        self.assertTrue(simple.winfo_viewable())
        self.assertEqual(simple.cget("text"), "3 en cola · 1 con error")
        self.assertEqual(show_simple.cget("text"), "Revisar cola")
        show_simple.invoke()
        self.wait_for_refresh()
        dialog = self.monitor.dialog
        self.assertEqual(len(dialog.tree.get_children()), 3)
        self.assertFalse(dialog.buttons[Action.ERRORS].instate(["disabled"]))
        self.app.theme.apply(True)
        self.app.root.update()
        self.assertEqual(str(dialog.tree.tag_configure("error", "foreground")), self.app.theme.palette.red)
        self.app._show_interface_mode("advanced")
        self.app.root.update()
        self.assertTrue(advanced.winfo_viewable())
        show_advanced.invoke()
        self.assertIs(self.monitor.dialog, dialog)
        self.assertEqual(advanced.cget("text"), simple.cget("text"))
        self.backend.cancel.assert_not_called()
        self.backend.restart.assert_not_called()

    @patch("moviu_server.queue_ui.QueueDialog.confirm", return_value=False)
    def test_confirmation_defaults_to_no_and_scope_never_widens(self, confirm):
        self.monitor.open()
        self.wait_for_refresh()
        dialog = self.monitor.dialog
        dialog.selector.current(2)
        dialog._select()
        self.assertEqual(dialog.printer, "Oficina")
        self.assertTrue(dialog.buttons[Action.ERRORS].instate(["disabled"]))
        self.assertEqual(len(dialog.tree.get_children()), 1)
        dialog.buttons[Action.REPAIR].invoke()
        self.assertIn("Oficina", confirm.call_args.args[1])
        self.assertIn("todas las impresoras", confirm.call_args.args[1])
        self.backend.cancel.assert_not_called()
        self.backend.restart.assert_not_called()
        self.monitor._show(replace(self.initial, printers=("Caja",), jobs=self.jobs[:2]))
        self.assertEqual(dialog.printer, "Oficina")
        self.assertTrue(dialog.buttons[Action.CLEAR].instate(["disabled"]))

    def test_spanish_confirmation_opens_with_cancel_as_default(self):
        self.monitor.open()
        self.wait_for_refresh()
        dialog = self.monitor.dialog
        for accept in (False, True):
            labels = []

            def interact():
                window = dialog.grab_current()
                if window is None:
                    dialog.after(30, interact)
                    return
                panel = window.winfo_children()[0]
                buttons = [c for c in panel.winfo_children() if c.winfo_class() == "TButton"]
                labels.extend(b.cget("text") for b in buttons)
                chosen = next(b for b in buttons if str(b.cget("default")) == "active")
                labels.append(chosen.cget("text"))
                if accept:
                    chosen = next(b for b in buttons if b is not chosen)
                chosen.invoke()

            dialog.after(60, interact)
            self.assertEqual(dialog.confirm(Action.REPAIR, "Dos trabajos"), accept)
            self.assertCountEqual(labels[:2], ["Cancelar", "Limpiar y reiniciar"])
            self.assertEqual(labels[-1], "Cancelar")

    @patch("moviu_server.queue_ui.QueueDialog.confirm", return_value=True)
    def test_action_uses_snapshot_while_a_poll_or_dialog_close_is_pending(self, confirm):
        self.monitor.open()
        self.wait_for_refresh()
        dialog = self.monitor.dialog
        guard = threading.Event()
        self.addCleanup(guard.set)
        self.backend.cancel.side_effect = lambda *_args: guard.wait(3)
        self.backend.read.return_value = replace(self.initial, jobs=self.jobs[1:])
        dialog.buttons[Action.ERRORS].invoke()
        self.assertTrue(self.monitor._working)
        for button in dialog.buttons.values():
            self.assertTrue(button.instate(["disabled"]))
        self.monitor.request(Action.CLEAR)
        confirm.assert_called_once()
        dialog._close()
        guard.set()
        self.wait_for_refresh()
        self.backend.cancel.assert_called_once_with((self.jobs[0],), True)
        self.backend.restart.assert_not_called()
        self.assertIsNone(self.monitor.dialog)
        self.assertEqual(self.monitor.cards[0][0].cget("text"), "2 trabajos en cola")

    def test_service_unavailable_stopped_and_empty(self):
        self.monitor.open()
        self.wait_for_refresh()
        dialog = self.monitor.dialog
        self.monitor._show(QueueSnapshot(Service.UNAVAILABLE, detail="CUPS no disponible"))
        self.assertIn("CUPS", dialog.empty.cget("text"))
        self.assertTrue(all(b.instate(["disabled"]) for b in dialog.buttons.values()))
        self.monitor._show(QueueSnapshot(Service.STOPPED, can_restart=True))
        self.assertEqual(dialog.buttons[Action.RESTART].cget("text"), "Iniciar servicio")
        self.assertFalse(dialog.buttons[Action.RESTART].instate(["disabled"]))
        self.monitor._show(replace(self.initial, jobs=()))
        self.assertTrue(dialog.buttons[Action.REPAIR].instate(["disabled"]))
        self.assertEqual(dialog.buttons[Action.RESTART].cget("text"), "Reiniciar servicio")

    def test_home_polls_only_while_visible_and_does_not_overlap(self):
        self.app.root.withdraw()
        self.app.root.update()
        self.monitor._last_read = 0
        with patch.object(self.monitor, "refresh") as refresh:
            self.monitor._tick()
            refresh.assert_not_called()
            self.app.root.deiconify()
            self.app.root.update()
            self.assertTrue(self.monitor.cards[1][0].winfo_viewable())
            refresh.reset_mock()
            self.monitor._tick()
            refresh.assert_called_once()
        self.monitor.refresh()
        self.monitor.refresh()
        self.wait_for_refresh()
        self.backend.read.assert_called_once()
