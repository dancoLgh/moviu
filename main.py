"""Entry point for launching the Moviu print desktop app."""

import os
import sys
from pathlib import Path


def packaged_self_test() -> int:
    """Check native dependencies and bundled print resources before an update."""

    import ssl

    from moviu_server import app as _app  # noqa: F401

    from moviu_server.codes import render_barcode
    from moviu_server.documents import render_svg
    from moviu_server.print_queue import Service, local_backend
    from moviu_server.tickets import render_text, render_ticket

    ssl.create_default_context()
    # Exercise dynamically loaded codecs, native modules and all three fonts.
    # This path runs before the updater replaces a working installation.
    render_text("Moviu", 384)
    render_ticket({
        "title": "Moviu",
        "items": [{"label": "Café", "amount": "₲ 1"}],
        "total": "₲ 1",
        "qr": "Moviu",
    }, 384)
    render_barcode({"type": "ean8", "value": "7791234"}, 384)
    render_svg('<svg viewBox="0 0 8 1"><rect width="4" height="1"/></svg>', 384)

    # CUPS and the Windows spooler are optional at startup. Only probe a
    # live queue when a packaging test has explicitly provided one.
    backend = local_backend()
    test_printer = os.environ.get("MOVIU_SELF_TEST_PRINTER")
    if test_printer:
        snapshot = backend.read()
        if snapshot.service != Service.RUNNING:
            return 2
        if test_printer not in snapshot.printers:
            return 3
        expected = os.environ.get("MOVIU_SELF_TEST_JOB")
        if expected and not any(str(job.number) == expected for job in snapshot.visible(test_printer)):
            return 4

    marker_path = os.environ.get("MOVIU_SELF_TEST_FILE")
    marker_token = os.environ.get("MOVIU_SELF_TEST_TOKEN")
    if marker_path and marker_token:
        Path(marker_path).write_text(marker_token, encoding="ascii")
    return 0


def main() -> None:
    if "--self-test" in sys.argv:
        try:
            exit_code = packaged_self_test()
        except Exception:  # noqa: BLE001
            exit_code = 1
        raise SystemExit(exit_code)

    from moviu_server.app import main as run_desktop_app

    run_desktop_app()


if __name__ == "__main__":
    if sys.platform == "win32":
        from multiprocessing import freeze_support

        freeze_support()
    main()
