"""Exercise the Windows handoff against a disposable copy of the release binary."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

from moviu_server import updater


def smoke_test(binary: Path, home: Path) -> None:
    target = home / "Moviu Test.exe"
    staged = home / "staged.exe"
    target.write_bytes(b"previous version")
    shutil.copyfile(binary, staged)
    config_dir = home / ".moviu_printer"
    config_dir.mkdir()
    config = config_dir / "config.json"
    settings = dict(setup_completed=True, api_key="test-key", theme="dark", simulate_printer=True)
    config.write_text(json.dumps(dict(settings, github_token="obsolete")), encoding="utf-8")
    environment = {
        "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData"),
        "MOVIU_TEST_EXE": str(target),
    }
    with patch.dict(os.environ, environment), patch.object(updater, "CONFIG_DIR", config_dir):
        updater.verify_staged_update(staged, timeout=45)
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            helper = updater.launch_self_update(staged, executable=target, parent_pid=parent.pid)
            assert target.read_bytes() == b"previous version"
        finally:
            parent.terminate()
            parent.wait(timeout=10)
        try:
            assert helper.wait(timeout=60) == 0, "Windows did not confirm the updated app started"
            assert not staged.exists() and not target.with_suffix(".exe.old").exists()
            assert hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(binary.read_bytes()).digest()
            assert json.loads(config.read_text(encoding="utf-8")) == settings
            print("Windows replaced the binary, confirmed startup and migrated the settings.")
        finally:
            # Stop only the test copy, including its PyInstaller child.
            subprocess.run(
                [
                    "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "$copies = Get-Process -Name 'Moviu Test' -ErrorAction SilentlyContinue | "
                    "Where-Object { $_.Path -eq $env:MOVIU_TEST_EXE }; "
                    "$copies | Stop-Process -Force -ErrorAction SilentlyContinue; "
                    "$copies | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue",
                ],
                timeout=15,
            )


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("This release smoke test requires Windows.")
    with tempfile.TemporaryDirectory(prefix="Moviu José ") as directory:
        smoke_test(Path(sys.argv[1]).resolve(), Path(directory).resolve())
