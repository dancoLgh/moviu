"""Read the operating system's application color preference without changing it."""

from __future__ import annotations

from configparser import ConfigParser, Error
import os
from pathlib import Path
import re
import subprocess
import sys


def _read_setting(*command: str) -> str:
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        # External desktop utilities need the system libraries, outside PyInstaller.
        env["LD_LIBRARY_PATH"] = env.get("LD_LIBRARY_PATH_ORIG", "")
    try:
        result = subprocess.run(
            command, env=env, capture_output=True, timeout=0.4, text=True, errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip().strip("'").lower() if result.returncode == 0 else ""


def _desktop_file_preference() -> bool | None:
    directory = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    for name in ("kdeglobals", "gtk-4.0/settings.ini", "gtk-3.0/settings.ini"):
        settings = ConfigParser(interpolation=None, strict=False)
        try:
            settings.read(directory / name, encoding="utf-8")
            background = settings.get("Colors:Window", "BackgroundNormal", fallback="")
            if background:
                r, g, b = map(int, background.split(",")[:3])
                return (r * 299 + g * 587 + b * 114) < 128000
            if settings.has_option("Settings", "gtk-application-prefer-dark-theme"):
                return settings.getboolean("Settings", "gtk-application-prefer-dark-theme")
            theme = settings.get("General", "ColorScheme", fallback="") or settings.get(
                "Settings", "gtk-theme-name", fallback=""
            )
            if theme:
                return "dark" in theme.lower()
        except (Error, ValueError):
            continue
    return None


def _linux_dark() -> bool:
    if theme := os.environ.get("GTK_THEME"):
        return "dark" in theme.lower()
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        response = _read_setting(
            "gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
            "--object-path", "/org/freedesktop/portal/desktop",
            "--method", "org.freedesktop.portal.Settings.Read",
            "org.freedesktop.appearance", "color-scheme",
        )
        # The portal returns a nested GVariant. Zero means no preference.
        if match := re.search(r"\buint32 ([12])\b", response):
            return match[1] == "1"
    interface = ("gsettings", "get", "org.gnome.desktop.interface")
    scheme = _read_setting(*interface, "color-scheme")
    if scheme in ("prefer-light", "prefer-dark"):
        return scheme == "prefer-dark"
    preference = _desktop_file_preference()
    return preference if preference is not None else "dark" in _read_setting(*interface, "gtk-theme")


def system_is_dark() -> bool:
    """Use the light theme on systems that don't expose an appearance setting."""
    if sys.platform == "win32":
        import winreg

        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except OSError:
            return False
    if sys.platform.startswith("linux"):
        return _linux_dark()
    if sys.platform == "darwin":
        return _read_setting("defaults", "read", "-g", "AppleInterfaceStyle") == "dark"
    return False
