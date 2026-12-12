"""Application configuration utilities."""

from __future__ import annotations

import json
import logging
import secrets
from dataclasses import dataclass, asdict, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional

CONFIG_DIR = Path.home() / ".moviu_printer"
CONFIG_FILE = CONFIG_DIR / "config.json"
VERSION = "1.10.0"
THEMES = ("system", "light", "dark")


@dataclass
class AppConfig:
    """Configuration for the local printing server."""

    host: str = "0.0.0.0"
    port: int = 9000
    api_key: str = field(default_factory=lambda: secrets.token_hex(16))
    allow_without_api_key: bool = False
    printer_host: str = "127.0.0.1"
    printer_port: int = 9100
    printer_width: int = 576
    printer_gamma: int = 500
    cut_margin_lines: int = 2
    simulate_printer: bool = False
    auto_start: bool = False
    server_autostart: bool = False
    setup_completed: bool = False
    configuration_template: str = ""
    default_interface_mode: str = "simple"
    usb_bridge_enabled: bool = False
    usb_bridge_port: int = 9100
    usb_bridge_printer: str = ""
    usb_bridge_autostart: bool = False
    ssl_cert_path: str = str(CONFIG_DIR / "cert.pem")
    ssl_key_path: str = str(CONFIG_DIR / "key.pem")
    theme: str = "system"

    @property
    def bind_host(self) -> str:
        """Network scope is independent of whether an API key is required."""
        return self.host

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "AppConfig":
        data = data or {}
        host = data.get("host", cls.host)
        cut_margin_lines = int(data.get("cut_margin_lines", cls.cut_margin_lines))
        if not 0 <= cut_margin_lines <= 20:
            cut_margin_lines = cls.cut_margin_lines
        allow_without_api_key = bool(data.get("allow_without_api_key", False))
        default_interface_mode = data.get("default_interface_mode", "advanced")
        if default_interface_mode not in {"simple", "advanced"}:
            default_interface_mode = "advanced"
        theme = data.get("theme", cls.theme)
        return cls(
            host=host,
            port=int(data.get("port", cls.port)),
            api_key=data.get("api_key", secrets.token_hex(16)),
            allow_without_api_key=allow_without_api_key,
            printer_host=data.get("printer_host", cls.printer_host),
            printer_port=int(data.get("printer_port", cls.printer_port)),
            printer_width=int(data.get("printer_width", cls.printer_width)),
            printer_gamma=int(data.get("printer_gamma", cls.printer_gamma)),
            cut_margin_lines=cut_margin_lines,
            simulate_printer=bool(data.get("simulate_printer", cls.simulate_printer)),
            auto_start=bool(data.get("auto_start", cls.auto_start)),
            server_autostart=bool(data.get("server_autostart", False)),
            # Configurations saved before the wizard already belong to a
            # configured installation. Never replace them on an upgrade.
            setup_completed=bool(data.get("setup_completed", True)),
            configuration_template=data.get("configuration_template", ""),
            default_interface_mode=default_interface_mode,
            usb_bridge_enabled=bool(data.get("usb_bridge_enabled", cls.usb_bridge_enabled)),
            usb_bridge_port=int(data.get("usb_bridge_port", cls.usb_bridge_port)),
            usb_bridge_printer=data.get("usb_bridge_printer", cls.usb_bridge_printer),
            usb_bridge_autostart=bool(
                data.get("usb_bridge_autostart", cls.usb_bridge_autostart)
            ),
            ssl_cert_path=data.get("ssl_cert_path", str(cls.ssl_cert_path)),
            ssl_key_path=data.get("ssl_key_path", str(cls.ssl_key_path)),
            theme=theme if theme in THEMES else cls.theme,
        )


def load_config() -> AppConfig:
    """Load configuration from disk."""

    if CONFIG_FILE.exists():
        with CONFIG_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        config = AppConfig.from_dict(data)
        if isinstance(data, dict) and "github_token" in data:
            # Drop only the obsolete credential, preserving even unrecognized settings.
            del data["github_token"]
            try:
                _write_config(data)
            except OSError:
                logging.getLogger(__name__).warning(
                    "No se pudo retirar la credencial obsoleta de la configuración"
                )
        return config
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    cfg = AppConfig()
    save_config(cfg)
    return cfg


def save_config(config: AppConfig) -> None:
    """Persist configuration to disk."""

    _write_config(asdict(config))


def _write_config(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=CONFIG_DIR, delete=False
        ) as fh:
            temporary_path = Path(fh.name)
            json.dump(data, fh, indent=2)
        temporary_path.replace(CONFIG_FILE)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
