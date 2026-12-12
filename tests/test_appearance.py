import os
from pathlib import Path
import subprocess
import sys
import tempfile
from tkinter import ttk
import unittest
from unittest.mock import MagicMock, patch

from moviu_server.appearance import system_is_dark
from moviu_server.ui_theme import DARK, LIGHT
from tests.test_simple_mode import DesktopWindowTestCase
from tests.test_ui_layout import descendants


class AppearanceDetectionTests(unittest.TestCase):
    def test_windows_reads_the_app_preference_and_handles_a_missing_key(self):
        registry = MagicMock()
        with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"winreg": registry}):
            for value, dark in ((0, True), (1, False)):
                registry.QueryValueEx.return_value = (value, 4)
                self.assertEqual(system_is_dark(), dark)
                self.assertEqual(registry.QueryValueEx.call_args.args[1], "AppsUseLightTheme")
            registry.OpenKey.side_effect = FileNotFoundError
            self.assertFalse(system_is_dark())

    def test_freedesktop_preference_and_gnome_fallback(self):
        with (
            patch.object(sys, "platform", "linux"),
            patch.dict(os.environ, {"GTK_THEME": "", "DBUS_SESSION_BUS_ADDRESS": "session"}),
            patch("moviu_server.appearance._read_setting") as read,
        ):
            for response, dark in (("(<<uint32 1>>,)", True), ("(<uint32 2>,)", False)):
                read.return_value = response
                self.assertEqual(system_is_dark(), dark)
            read.side_effect = ["(<<uint32 0>>,)", "prefer-dark", "", "prefer-light"]
            self.assertTrue(system_is_dark())
            self.assertFalse(system_is_dark())

    def test_linux_theme_files_and_environment_without_desktop_tools(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(sys, "platform", "linux"),
            patch.dict(os.environ, {"XDG_CONFIG_HOME": directory, "GTK_THEME": ""}),
            patch("moviu_server.appearance.subprocess.run", side_effect=FileNotFoundError),
        ):
            self.assertFalse(system_is_dark())
            gtk = Path(directory) / "gtk-3.0"
            gtk.mkdir()
            (gtk / "settings.ini").write_text("[Settings]\ngtk-theme-name=Adwaita-dark")
            self.assertTrue(system_is_dark())
            kde = Path(directory) / "kdeglobals"
            kde.write_text("[Colors:Window]\nBackgroundNormal=245,243,245")
            self.assertFalse(system_is_dark())
            kde.write_text("[General]\nColorScheme=BreezeDark")
            self.assertTrue(system_is_dark())
            os.environ["GTK_THEME"] = "Adwaita:light"
            self.assertFalse(system_is_dark())
            os.environ["GTK_THEME"] = "Adwaita:dark"
            self.assertTrue(system_is_dark())

    def test_slow_desktop_tools_do_not_prevent_startup(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(sys, "platform", "linux"),
            patch.dict(os.environ, {"XDG_CONFIG_HOME": directory, "GTK_THEME": ""}),
            patch("moviu_server.appearance.subprocess.run", side_effect=subprocess.TimeoutExpired("get", .4)),
        ):
            self.assertFalse(system_is_dark())


class AppearanceWindowTests(DesktopWindowTestCase):
    def choose(self, app, value):
        button = next(
            widget for widget in descendants(app.viewport)
            if isinstance(widget, ttk.Radiobutton) and widget.winfo_viewable()
            and str(widget.cget("value")) == value
        )
        button.invoke()
        app.root.update_idletasks()

    @patch("moviu_server.app.save_config")
    @patch("moviu_server.app.system_is_dark", return_value=True)
    def test_follow_changes_and_ignore_a_late_result_after_manual_selection(self, detect, save):
        app = self.make_app("advanced")
        self.assertIs(app.theme.palette, DARK)
        self.assertEqual(app.theme_var.get(), "system")
        detect.return_value = False
        app._refresh_system_theme()
        app.ui_callback_queue.get(timeout=2)()
        app.root.update_idletasks()
        self.assertIs(app.theme.palette, LIGHT)
        self.assertEqual(app.log_widget.cget("background"), LIGHT.surface)
        save.assert_not_called()

        app._refresh_system_theme()
        stale = app.ui_callback_queue.get(timeout=2)
        self.choose(app, "dark")
        stale()
        self.assertIs(app.theme.palette, DARK)
        self.assertEqual(app.log_widget.cget("background"), DARK.surface)
        self.assertEqual(app.viewport.canvas.cget("background"), DARK.background)
        self.assertEqual(save.call_args.args[0].theme, "dark")
        detect.reset_mock()
        app._refresh_system_theme()
        detect.assert_not_called()
        self.choose(app, "system")
        app.ui_callback_queue.get(timeout=2)()
        self.assertIs(app.theme.palette, LIGHT)
        self.assertEqual(save.call_args.args[0].theme, "system")

    @patch("moviu_server.app.save_config")
    @patch("moviu_server.app.system_is_dark")
    def test_both_views_and_settings_share_the_choice_without_saving_drafts(self, detect, save):
        app = self.make_app("simple", theme="dark")
        detect.assert_not_called()
        self.assertIs(app.theme.palette, DARK)
        self.choose(app, "light")
        self.assertIs(app.theme.palette, LIGHT)
        app._show_interface_mode("advanced")
        app.nav_buttons["printers"].invoke()
        app.root.update()
        app.printer_port_var.set("unfinished")
        with patch.object(app, "stop_server") as stop:
            self.choose(app, "dark")
            stop.assert_not_called()
        self.assertTrue(app.pages["printers"].winfo_viewable())
        self.assertEqual(app.printer_port_var.get(), "unfinished")
        self.assertEqual(save.call_args.args[0].printer_port, 9100)
        self.assertEqual(save.call_args.args[0].theme, "dark")
        self.assertEqual(app.theme.style.lookup("TEntry", "foreground"), DARK.ink)
        app.nav_buttons["settings"].invoke()
        app.root.update()
        buttons = {
            str(widget.cget("value")): widget for widget in descendants(app.pages["settings"])
            if isinstance(widget, ttk.Radiobutton) and str(widget.cget("variable")) == str(app.theme_var)
        }
        self.assertEqual(set(buttons), {"system", "light", "dark"})
        self.assertTrue(buttons["dark"].instate(["selected"]))
        buttons["light"].invoke()
        self.assertIs(app.theme.palette, LIGHT)

    @patch("moviu_server.app.messagebox.showerror")
    @patch("moviu_server.app.save_config", side_effect=OSError("disk full"))
    def test_failed_persistence_restores_selection_and_colors(self, save, error):
        app = self.make_app("simple", theme="light")
        self.choose(app, "dark")
        self.assertEqual(app.theme_var.get(), "light")
        self.assertEqual(app.config.theme, "light")
        self.assertIs(app.theme.palette, LIGHT)
        error.assert_called_once()

    def test_open_wizard_and_icons_follow_colors_without_recreating_controls(self):
        app = self.make_app("advanced", theme="light")
        app.open_setup_wizard()
        wizard = app._setup_wizard
        wizard.choices[1][0].invoke()
        app.root.update()
        icon = app.theme.icon("home")
        app.theme.apply(True)
        app.root.update_idletasks()
        self.assertEqual(wizard.template_var.get(), "chepos")
        self.assertEqual(wizard.cget("background"), DARK.background)
        self.assertEqual(app.theme.style.lookup("Selected.Muted.TLabel", "background"), DARK.tint)
        resource_count = len(app.theme.images)
        for _ in range(3):
            app.theme.apply(False)
            app.theme.apply(True)
        self.assertEqual(len(app.theme.images), resource_count)
        self.assertIs(icon, app.theme.icon("home"))
        self.assertEqual(wizard.template_var.get(), "chepos")
