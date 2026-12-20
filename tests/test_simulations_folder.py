import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from queue import SimpleQueue
from tkinter import ttk
from unittest.mock import patch

from moviu_server.app import DesktopApp
from tests.test_simple_mode import DesktopWindowTestCase
from tests.test_ui_layout import descendants


class SimulationsFolderWindowTests(DesktopWindowTestCase):
    def test_printers_and_activity_open_the_same_folder_without_changing_settings(self):
        app = self.make_app("advanced", "dark")
        opened = threading.Event()
        with (
            tempfile.TemporaryDirectory() as home,
            patch("moviu_server.app.CONFIG_DIR", Path(home) / "Moviu Test"),
            patch("moviu_server.app.os.startfile", create=True) as startfile,
            patch("moviu_server.app.subprocess.run") as launch,
        ):
            startfile.side_effect = lambda path: opened.set()
            launch.side_effect = lambda args, **kwargs: opened.set()
            folder = Path(home) / "Moviu Test" / "simulated_jobs"
            previous = folder / "ticket.png"
            for page, label, enabled in (
                ("printers", "Abrir carpeta", False),
                ("printers", "Abrir carpeta", True),
                ("activity", "Abrir simulaciones", False),
            ):
                with self.subTest(page=page, enabled=enabled):
                    app.simulate_var.set(enabled)
                    app.nav_buttons[page].invoke()
                    app.root.update()
                    button, = (
                        w for w in descendants(app.pages[page])
                        if isinstance(w, ttk.Button) and w.cget("text") == label
                    )
                    self.assertTrue(button.winfo_viewable())
                    if page == "printers":
                        self.assertTrue(any(
                            isinstance(w, ttk.Checkbutton) and w.cget("text") == "Simular impresión"
                            for w in button.master.winfo_children()
                        ))
                    startfile.reset_mock()
                    launch.reset_mock()
                    opened.clear()
                    button.invoke()
                    self.assertTrue(opened.wait(timeout=5))
                    self.assertTrue(folder.is_dir())
                    self.assertEqual(app.simulate_var.get(), enabled)
                    if os.name == "nt":
                        startfile.assert_called_once_with(folder)
                        launch.assert_not_called()
                    else:
                        opener = "open" if sys.platform == "darwin" else "xdg-open"
                        self.assertEqual(launch.call_args.args[0], [opener, str(folder)])
                        self.assertTrue(launch.call_args.kwargs["check"])
                    if enabled:
                        previous.write_bytes(b"saved")
            self.assertEqual(previous.read_bytes(), b"saved")


class SimulationsFolderTests(unittest.TestCase):
    def setUp(self):
        self.app = DesktopApp.__new__(DesktopApp)
        self.app._closing = False
        self.app.ui_callback_queue = SimpleQueue()

    def assert_folder_error(self, path):
        with patch("moviu_server.app.messagebox.showerror") as dialog, self.assertLogs(level="ERROR"):
            self.app._open_simulations_folder()
            dialog.assert_not_called()
            self.app.ui_callback_queue.get_nowait()()
        self.assertIn(str(path), dialog.call_args.args[1])

    def test_creation_failure_shows_the_path_and_keeps_existing_file(self):
        with tempfile.TemporaryDirectory() as home, patch("moviu_server.app.CONFIG_DIR", Path(home)):
            conflict = Path(home) / "simulated_jobs"
            conflict.write_bytes(b"existing")
            self.assert_folder_error(conflict)
            self.assertEqual(conflict.read_bytes(), b"existing")

    def test_packaged_linux_uses_system_libraries_and_reports_opener_errors(self):
        with (
            tempfile.TemporaryDirectory() as home,
            patch("moviu_server.app.CONFIG_DIR", Path(home)),
            patch("moviu_server.app.os") as system,
            patch("moviu_server.app.sys", platform="linux", frozen=True),
            patch("moviu_server.app.subprocess.run") as launch,
        ):
            system.name = "posix"
            system.environ = {"LD_LIBRARY_PATH": "/bundled", "LD_LIBRARY_PATH_ORIG": "/system"}
            launch.side_effect = subprocess.CalledProcessError(3, "xdg-open")
            self.assert_folder_error(Path(home) / "simulated_jobs")
            self.assertEqual(launch.call_args.kwargs["env"]["LD_LIBRARY_PATH"], "/system")
            self.assertEqual(system.environ["LD_LIBRARY_PATH"], "/bundled")
