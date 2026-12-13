"""Exercise libcups against a private unprivileged scheduler, never the host's queue."""

from __future__ import annotations

import getpass
import grp
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time

from moviu_server.cups_queue import CupsQueue
from moviu_server.print_queue import Action, JobState, Service, maintain


def smoke_test(directory: Path) -> None:
    if os.geteuid() == 0:
        raise RuntimeError("Run this test as an unprivileged user.")
    for name in ("etc", "run", "spool", "cache", "tmp", "log"):
        (directory / name).mkdir()
    socket = str(directory / "run/cups.sock")
    prefix = Path(shutil.which("cupsd") or "/usr/sbin/cupsd").parent.parent
    group = grp.getgrgid(os.getgid()).gr_name
    files = directory / "cups-files.conf"
    files.write_text(f"""ServerRoot {directory}/etc
StateDir {directory}/run
RequestRoot {directory}/spool
CacheDir {directory}/cache
TempDir {directory}/tmp
ServerBin {prefix}/lib/cups
DataDir {prefix}/share/cups
DocumentRoot {prefix}/share/doc/cups
AccessLog {directory}/log/access
ErrorLog {directory}/log/error
PageLog {directory}/log/page
User {getpass.getuser()}
Group {group}
SystemGroup {group}
FileDevice Yes
""")
    config = directory / "cupsd.conf"
    config.write_text(f"""Listen {socket}
Browsing Off
WebInterface No
LogLevel warn
DefaultAuthType None
<Location />
  Order deny,allow
  Allow all
</Location>
<Policy default>
  <Limit All>
    Order deny,allow
    Allow all
  </Limit>
</Policy>
""")

    def run(command, *args):
        program = shutil.which(command) or str(prefix / "sbin" / command)
        subprocess.run([program, "-h", socket, *args], check=True, input=b"test\n", timeout=10)

    with subprocess.Popen([str(prefix / "sbin/cupsd"), "-f", "-s", files, "-c", config]) as scheduler:
        try:
            for _ in range(100):
                if scheduler.poll() is not None:
                    raise RuntimeError("The isolated CUPS server stopped unexpectedly")
                if Path(socket).is_socket():
                    break
                time.sleep(0.05)
            assert Path(socket).is_socket()
            backend = CupsQueue(socket)
            assert backend.read().service == Service.RUNNING
            for printer in ("MoviuTest", "MoviuOther"):
                run("lpadmin", "-p", printer, "-v", "file:/dev/null", "-m", "raw", "-E")
                run("lp", "-d", printer, "-H", "hold", "-t", "Ticket número 24")
            run("cupsdisable", "MoviuTest")
            before = backend.read()
            assert before.printers == ("MoviuOther", "MoviuTest"), before
            assert before.problems == {"MoviuTest": "Impresora en pausa"}, before
            assert len(before.jobs) == 2 and all(j.state == JobState.HELD for j in before.jobs)
            assert before.jobs[0].title == "Ticket número 24"
            assert not before.allows(Action.ERRORS, None)
            assert not before.can_restart
            run("lp", "-d", "MoviuTest", "-H", "hold", "-t", "Nuevo")
            result = maintain(backend, before, Action.CLEAR, "MoviuTest")
            assert not result.warning, result
            assert [j.title for j in result.snapshot.visible("MoviuTest")] == ["Nuevo"]
            assert len(result.snapshot.visible("MoviuOther")) == 1
            result = maintain(backend, result.snapshot, Action.CLEAR, None)
            assert not result.warning and not result.snapshot.jobs, result
            print("CUPS held and paused jobs, scoped cancellation, new jobs and full cleanup passed.")
        finally:
            scheduler.terminate()
            scheduler.wait(timeout=10)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="moviu-cups-") as folder:
        smoke_test(Path(folder))
