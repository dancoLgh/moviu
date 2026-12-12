from tkinter import ttk
from unittest.mock import patch

from tests.test_simple_mode import DesktopWindowTestCase


def descendants(parent):
    for widget in parent.winfo_children():
        yield widget
        yield from descendants(widget)


class ConfigurationLayoutTests(DesktopWindowTestCase):
    def test_updates_have_a_manual_action_without_a_credential_field(self):
        app = self.make_app("advanced")
        widgets = list(descendants(app.pages["settings"]))
        self.assertEqual(app.update_button.cget("text"), "Buscar actualizaciones")
        self.assertFalse(any(isinstance(w, ttk.Entry) for w in widgets))
        self.assertFalse(any(
            "token" in str(w.cget("text")).lower() for w in widgets if isinstance(w, ttk.Label)
        ))

    def test_each_setting_is_editable_on_its_own_page_only(self):
        app = self.make_app("advanced")
        groups = {
            "printers": (
                app.printer_host_var, app.printer_port_var, app.printer_width_var,
                app.cut_margin_lines_var, app.simulate_var, app.bridge_enabled_var,
                app.bridge_port_var, app.bridge_printer_var, app.bridge_autostart_var,
            ),
            "connection": (app.host_var, app.port_var, app.allow_without_api_key_var),
            "settings": (app.auto_start_var, app.server_autostart_var),
        }
        owners = {}
        for name, page in app.pages.items():
            for widget in descendants(page):
                if isinstance(widget, ttk.Checkbutton):
                    variable = widget.cget("variable")
                elif isinstance(widget, (ttk.Entry, ttk.Spinbox, ttk.Combobox)):
                    variable = widget.cget("textvariable")
                else:
                    continue
                owners.setdefault(str(variable), []).append(name)

        for owner, variables in groups.items():
            for variable in variables:
                self.assertEqual(owners[str(variable)], [owner])

    def test_navigation_shows_one_page_and_one_save_action_per_settings_page(self):
        app = self.make_app("advanced")
        for name, button in app.nav_buttons.items():
            with self.subTest(name=name):
                button.invoke()
                app.root.update()
                visible = [key for key, page in app.pages.items() if page.winfo_viewable()]
                self.assertEqual(visible, [name])
                actions = [
                    child.cget("text") for child in descendants(app.pages[name])
                    if isinstance(child, ttk.Button) and child.winfo_viewable()
                ]
                expected = int(name in {"printers", "connection", "settings"})
                self.assertEqual(actions.count("Guardar cambios"), expected)
                if name == "connection":
                    self.assertEqual(actions.count("Habilitar acceso en la red local"), 1)
                    self.assertEqual(actions.count("Abrir portal de instalación"), 1)

    def test_help_links_to_public_examples_without_sending_local_settings(self):
        app = self.make_app("advanced")
        app.nav_buttons["help"].invoke()
        app.root.update()
        examples = next(
            widget for widget in descendants(app.pages["help"])
            if isinstance(widget, ttk.Button) and widget.cget("text") == "Ver ejemplos de impresión"
        )
        with patch("moviu_server.app.webbrowser.open") as browser:
            examples.invoke()
        browser.assert_called_once_with("https://dancolgh.github.io/moviu/#desarrolladores")

    def test_copy_api_url_uses_the_address_shown_on_home(self):
        app = self.make_app("advanced")
        app.full_url_var.set("https://192.168.1.20:9000")
        with patch.object(app.root, "clipboard_clear"), patch.object(app.root, "clipboard_append") as append:
            app.copy_url_btn.invoke()
            append.assert_called_once_with(app.full_url_var.get())

    def test_small_window_scrolls_to_the_focused_save_button(self):
        app = self.make_app("advanced")
        app.root.minsize(800, 400)
        app.root.geometry("950x480")
        app.nav_buttons["connection"].invoke()
        app.root.update()
        save = next(
            widget for widget in descendants(app.pages["connection"])
            if isinstance(widget, ttk.Button) and widget.cget("text") == "Guardar cambios"
        )
        canvas = app.viewport.canvas
        self.assertLess(canvas.yview()[1], 1)
        save.event_generate("<FocusIn>")
        app.root.update()
        self.assertGreaterEqual(save.winfo_rooty(), canvas.winfo_rooty())
        self.assertLessEqual(
            save.winfo_rooty() + save.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height()
        )
        app.nav_buttons["printers"].invoke()
        app.root.update()
        self.assertEqual(canvas.yview()[0], 0)

    def test_restoring_from_tray_keeps_selected_page_and_size(self):
        app = self.make_app("advanced")
        app.nav_buttons["connection"].invoke()
        app.root.update()
        previous_size = (app.root.winfo_width(), app.root.winfo_height())
        with patch.object(app.tray, "start"), patch.object(app.tray, "stop"):
            app._minimize_to_background()
            app.root.update()
            self.assertFalse(app.root.winfo_viewable())
            app._restore_from_tray()
            app.root.update()
        self.assertTrue(app.pages["connection"].winfo_viewable())
        self.assertEqual((app.root.winfo_width(), app.root.winfo_height()), previous_size)
