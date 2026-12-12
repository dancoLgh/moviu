import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from moviu_server import config
from moviu_server.config import AppConfig, load_config, save_config


class AppConfigTests(unittest.TestCase):
    def test_legacy_update_credential_is_removed_without_changing_other_settings(self):
        settings = {
            "api_key": "existing-key",
            "printer_host": "192.168.1.21",
            "theme": "dark",
            "unknown": {"enabled": True},
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(dict(settings, github_token="retired")), encoding="utf-8")
            with patch.multiple(config, CONFIG_DIR=path.parent, CONFIG_FILE=path):
                loaded = load_config()
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), settings)
                self.assertEqual(loaded.api_key, settings["api_key"])
                self.assertTrue(loaded.setup_completed)
                self.assertNotIn("github_token", asdict(loaded))
                save_config(loaded)
                self.assertNotIn("github_token", json.loads(path.read_text(encoding="utf-8")))

    def test_read_only_legacy_config_can_still_start_without_using_the_credential(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text('{"github_token":"retired","api_key":"existing-key"}', encoding="utf-8")
            with (
                patch.object(config, "CONFIG_FILE", path),
                patch.object(config, "_write_config", side_effect=PermissionError),
                self.assertLogs(config.__name__, "WARNING") as log,
            ):
                loaded = load_config()
            self.assertEqual(loaded.api_key, "existing-key")
            self.assertNotIn("github_token", asdict(loaded))
            self.assertNotIn("retired", str(log.output))

    def test_existing_configuration_keeps_api_key_required(self):
        config = AppConfig.from_dict({"host": "0.0.0.0", "api_key": "existing-key"})

        self.assertFalse(config.allow_without_api_key)
        self.assertEqual(config.bind_host, "0.0.0.0")
        self.assertEqual(config.api_key, "existing-key")

    def test_no_key_mode_preserves_selected_scope_across_config_round_trip(self):
        for host in ("127.0.0.1", "0.0.0.0", "192.168.1.20"):
            with self.subTest(host=host):
                restored = AppConfig.from_dict(asdict(AppConfig(host=host, allow_without_api_key=True)))
                self.assertTrue(restored.allow_without_api_key)
                self.assertEqual(restored.host, host)
                self.assertEqual(restored.bind_host, host)

    def test_startup_interface_defaults_and_round_trip(self):
        self.assertEqual(AppConfig().default_interface_mode, "simple")
        self.assertEqual(AppConfig.from_dict({}).default_interface_mode, "advanced")
        self.assertEqual(AppConfig.from_dict({"default_interface_mode": "invalid"}).default_interface_mode, "advanced")
        for mode in ("simple", "advanced"):
            self.assertEqual(
                AppConfig.from_dict(asdict(AppConfig(default_interface_mode=mode))).default_interface_mode, mode
            )

    def test_theme_defaults_to_system_and_preserves_an_explicit_choice(self):
        self.assertEqual(AppConfig().theme, "system")
        self.assertEqual(AppConfig.from_dict({"api_key": "legacy"}).theme, "system")
        for invalid in (None, "auto", 1, [], {}):
            self.assertEqual(AppConfig.from_dict({"theme": invalid}).theme, "system")
        for theme in ("system", "light", "dark"):
            self.assertEqual(AppConfig.from_dict(asdict(AppConfig(theme=theme))).theme, theme)

    def test_loopback_host_is_not_migrated_back_to_lan(self):
        config = AppConfig.from_dict({"host": "127.0.0.1"})

        self.assertEqual(config.bind_host, "127.0.0.1")

    def test_existing_configuration_defaults_to_two_cut_margin_lines(self):
        config = AppConfig.from_dict({})

        self.assertEqual(config.cut_margin_lines, 2)

    def test_invalid_persisted_cut_margin_uses_default(self):
        config = AppConfig.from_dict({"cut_margin_lines": 21})

        self.assertEqual(config.cut_margin_lines, 2)


if __name__ == "__main__":
    unittest.main()
