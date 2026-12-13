"""Windows hosted-runner test using a paused, disposable local printer."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from moviu_server.print_queue import Action, Service, maintain
from moviu_server.windows_queue import WindowsQueue


def smoke_test(binary: Path) -> None:
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("This test is restricted to disposable GitHub-hosted Windows runners.")

    import win32print

    name = f"MoviuTest-{uuid4().hex}"
    env = dict(os.environ, MOVIU_SELF_TEST_PRINTER=name)

    def powershell(script):
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference='Stop'; $name=$env:MOVIU_SELF_TEST_PRINTER; " + script],
            check=True, timeout=60, env=env,
        )

    powershell("""
        Start-Service -Name Spooler
        $driver = Get-PrinterDriver | Where-Object Name -eq 'Generic / Text Only'
        if (-not $driver) {
            Add-PrinterDriver -Name 'Generic / Text Only' -ErrorAction SilentlyContinue
            $driver = Get-PrinterDriver | Sort-Object Name | Select-Object -First 1
        }
        if (-not $driver) { throw 'No local printer driver on runner' }
        $port = (Get-PrinterPort | Where-Object Name -eq 'LPT1:').Name
        if (-not $port) { $port = 'FILE:' }
        Add-Printer -Name $name -DriverName $driver.Name -PortName $port
        Write-Output "Paused local test printer with driver $($driver.Name) on $port"
    """)
    try:
        def submit(title, pause=False):
            handle = win32print.OpenPrinter(name, {"DesiredAccess": win32print.PRINTER_ALL_ACCESS})
            try:
                if pause:
                    win32print.SetPrinter(handle, 0, None, win32print.PRINTER_CONTROL_PAUSE)
                assert win32print.GetPrinter(handle, 6)["Status"] & 1
                job_id = win32print.StartDocPrinter(handle, 1, (title, "", "RAW"))
                win32print.StartPagePrinter(handle)
                data = b"Moviu\r\n\f"
                assert win32print.WritePrinter(handle, data) == len(data)
                win32print.EndPagePrinter(handle)
                win32print.EndDocPrinter(handle)
                states = [(job["JobId"], job["Status"]) for job in win32print.EnumJobs(handle, 0, 10, 1)]
                print("Submitted job", job_id, "and observed native job IDs and flags", states, flush=True)
                return job_id
            finally:
                win32print.ClosePrinter(handle)

        backend = WindowsQueue()
        first = submit("Ticket 001", pause=True)
        for _ in range(10):
            before = backend.read()
            if before.visible(name):
                break
            time.sleep(0.2)
        assert before.service == Service.RUNNING, before
        assert [j.number for j in before.visible(name)] == [first], before
        assert not before.allows(Action.ERRORS, name)
        assert name in before.problems, before
        packaged = subprocess.run([str(binary), "--self-test"], timeout=50,
                                  env=dict(env, MOVIU_SELF_TEST_JOB=str(first)))
        print("Packaged queue check exited with", packaged.returncode, flush=True)
        second = submit("Ticket 002")
        clear = maintain(backend, before, Action.CLEAR, name)
        print("Clear result", clear.message, flush=True)
        for _ in range(10):
            current = backend.read()
            if [j.number for j in current.visible(name)] == [second]:
                break
            time.sleep(0.2)
        assert [j.number for j in current.visible(name)] == [second], current
        assert not any(j.printer != name for j in current.jobs), "Unexpected pre-existing print jobs"
        result = maintain(backend, current, Action.REPAIR, name)
        assert result.snapshot.service == Service.RUNNING, result
        assert not result.snapshot.visible(name) and not result.warning, result
        packaged.check_returncode()
        print("Windows queue, packaged monitor, scope, new jobs, cleanup and spooler restart passed.")
    finally:
        powershell("Remove-Printer -Name $name")


if __name__ == "__main__":
    smoke_test(Path(sys.argv[1]).resolve())
