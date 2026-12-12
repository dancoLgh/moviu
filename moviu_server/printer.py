"""Printer orchestration for the local API."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional
from uuid import uuid4

from .codes import CodeError, render_barcode, render_qr
from .config import CONFIG_DIR
from .documents import DocumentError, decode_pdf_data, render_image, render_pdf, render_svg
from .escpos import image_to_escpos
from .html_renderer import html_to_image
from .labels import LabelError, encode_label
from .system_printer import SystemPrinterError, driver_pdf_pages, print_raw_to_system_printer
from .tickets import TicketError, render_text, render_ticket


PrintMode = Literal[
    "html", "image", "pdf", "raw", "raw_text", "zpl", "hybrid",
    "text", "ticket", "svg", "qr", "barcode", "tspl", "epl", "cpcl",
]


@dataclass
class PrintJob:
    mode: PrintMode
    content: str | dict
    printer_host: str
    printer_port: int
    printer_name: Optional[str] = None
    auto_cut: bool = True
    code_page: Optional[str] = None
    gamma: Optional[int] = None
    cut_margin_lines: Optional[int] = None
    native_pdf: bool = False
    driver_dpi: int | None = None


class PrinterError(RuntimeError):
    """Domain-specific errors for job processing."""


_SEND_LOCKS: dict[tuple[str, int], threading.Lock] = {}
_SEND_LOCKS_GUARD = threading.Lock()


def _get_send_lock(host: str, port: int) -> threading.Lock:
    key = (host, port)
    with _SEND_LOCKS_GUARD:
        lock = _SEND_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SEND_LOCKS[key] = lock
        return lock


class PrintProcessor:
    """Handle conversions and network transmission."""

    def __init__(
        self,
        default_host: str,
        default_port: int,
        width: int = 576,
        gamma: int = 500,
        simulate: bool = False,
        cut_margin_lines: int = 2,
    ) -> None:
        self.default_host = default_host
        self.default_port = default_port
        self.width = width
        self.gamma_config = gamma
        self.simulate = simulate
        self.cut_margin_lines = cut_margin_lines

    def _get_actual_gamma(self, user_gamma: Optional[int]) -> float:
        """Convert user-friendly range (200-1000) to actual log-gamma (10.0-0.01).
        
        Neutral (500) is now shifted to be slightly darker (0.5 gamma)
        to satisfy the request for darker prints.
        1000 is extremely aggressive (approx 0.001 gamma).
        """
        val = user_gamma if user_gamma is not None else self.gamma_config
        # Center shifted to 350 to make 500 have a gamma of ~0.25 (quite dark)
        # And 1000 have a gamma of ~10^-2.6 (practically black)
        return float(10 ** ((350 - val) / 250))

    def process(self, job: PrintJob, simulate_override: Optional[bool] = None) -> dict:
        payload, preview = self._build_payload(job)
        simulate = self.simulate if simulate_override is None else simulate_override
        preview_data: dict | None = None

        payload_size = len(payload)
        payload_hash = hashlib.sha256(payload).hexdigest()[:16]
        job_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8]
        target_printer = job.printer_name
        target_host = job.printer_host or self.default_host
        target_port = job.printer_port or self.default_port

        if target_printer:
            logging.info(
                "Job %s prepared (mode=%s printer=%s bytes=%d sha256=%s)",
                job_id,
                job.mode,
                target_printer,
                payload_size,
                payload_hash,
                extra={"activity_summary": None},
            )
        else:
            logging.info(
                "Job %s prepared (mode=%s host=%s port=%s bytes=%d sha256=%s)",
                job_id,
                job.mode,
                target_host,
                target_port,
                payload_size,
                payload_hash,
                extra={"activity_summary": None},
            )

        if simulate:
            preview_data = self._simulate_output(job, payload, preview, job_id, payload_hash)
            status = "simulated"
            local_result: dict[str, object] | None = None
        else:
            local_result = None
            if target_printer:
                try:
                    local_result = print_raw_to_system_printer(
                        payload,
                        target_printer,
                        document_name=f"Moviu {job.mode.upper()} Print",
                    )
                except SystemPrinterError as exc:
                    raise PrinterError(str(exc)) from exc
                status = str(local_result.get("status", "sent"))
            else:
                self._send_to_printer(
                    payload, target_host, target_port, job_id=job_id, native_pdf=job.native_pdf
                )
                status = "sent"

        response = {
            "status": status,
            "job_id": job_id,
            "bytes": payload_size,
        }
        if target_printer:
            response["printer"] = target_printer
            if local_result and "message" in local_result:
                response["message"] = local_result["message"]
        else:
            response["host"] = target_host
            response["port"] = target_port
            if job.native_pdf and not simulate:
                response["message"] = f"PDF enviado directamente a {target_host}:{target_port}"
        if preview.get("pages"):
            response["pages"] = preview["pages"]
        if preview_data:
            response["preview"] = preview_data
        return response

    def _build_payload(self, job: PrintJob) -> tuple[bytes, dict]:
        try:
            return self._encode(job)
        except (CodeError, DocumentError, LabelError, SystemPrinterError, TicketError) as exc:
            raise PrinterError(str(exc)) from exc

    def _encode(self, job: PrintJob) -> tuple[bytes, dict]:
        mode, content = job.mode, job.content
        if mode in ("ticket", "barcode"):
            if not isinstance(content, dict):
                raise PrinterError(f"El modo {mode} requiere un objeto JSON en content")
            image = render_ticket(content, self.width) if mode == "ticket" else render_barcode(content, self.width)
        elif mode == "hybrid":
            return self._hybrid_payload(content, job.gamma)
        elif not isinstance(content, str):
            raise PrinterError(f"El modo {mode} requiere una cadena en content")
        elif mode == "raw_text":
            payload, text = self._decode_raw_text(content, job.code_page)
            return payload, {"text": text, "encoding": (job.code_page or "cp858").lower()}
        elif mode == "raw":
            payload = self._decode_raw(content)
            return payload, {"hex": payload.hex()}
        elif mode in ("zpl", "tspl", "epl", "cpcl"):
            if mode == "zpl":
                payload, text = self._decode_zpl(content, job.code_page)
            else:
                payload, text = encode_label(mode, content, job.code_page)
            return payload, {"text": text, "encoding": (job.code_page or "latin-1").strip().lower()}
        elif mode == "pdf":
            data = decode_pdf_data(content)
            if job.driver_dpi is not None:
                # Preview a named Windows queue without connecting to its driver.
                with driver_pdf_pages(data, job.driver_dpi) as (count, _):
                    return data, {"pdf": True, "pages": count}
            if job.native_pdf:
                return data, {"pdf": True}
            image = render_pdf(data, self.width)
        elif mode == "html":
            image = html_to_image(content, width=self.width)
        elif mode == "image":
            image = render_image(content, self.width)
        elif mode == "svg":
            image = render_svg(content, self.width)
        elif mode == "text":
            image = render_text(content, self.width)
        elif mode == "qr":
            image = render_qr(content, self.width)
        else:
            raise PrinterError(f"Modo no soportado: {mode}")

        preview = {"image": image}
        if mode == "html":
            preview["html"] = content
        return image_to_escpos(
            image,
            gamma=self._get_actual_gamma(job.gamma),
            cut=job.auto_cut,
            cut_margin_lines=self.cut_margin_lines if job.cut_margin_lines is None else job.cut_margin_lines,
        ), preview

    def _hybrid_payload(self, content: str | dict, gamma: Optional[int]) -> tuple[bytes, dict]:
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except (ValueError, RecursionError) as exc:
                raise PrinterError("Contenido hybrid inválido. Se esperaba JSON") from exc
        if not isinstance(content, dict) or not all(
            isinstance(content.get(key), str) and content[key] for key in ("image", "commands")
        ):
            raise PrinterError("Modo hybrid requiere 'image' y 'commands' en el JSON")
        image = render_image(content["image"], self.width)
        commands = self._decode_raw(content["commands"])
        raster = image_to_escpos(image, cut=False, gamma=self._get_actual_gamma(gamma))
        return raster + commands, {"image": image, "commands_hex": commands.hex()}

    @staticmethod
    def _decode_raw(content: str) -> bytes:
        """Decode transport-friendly strings (hex/base64) into bytes."""

        data = re.sub(r"\s+", "", content.strip())
        try:
            return bytes.fromhex(data)
        except ValueError:
            pass
        try:
            return base64.b64decode(data, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise PrinterError(
                "El contenido raw debe ser una cadena hexadecimal o base64"
            ) from exc

    @staticmethod
    def _decode_raw_text(content: str, code_page: Optional[str] = None) -> tuple[bytes, str]:
        r"""Decode \xNN escapes + newlines without mangling accented characters."""

        encoding = (code_page or "cp858").lower()
        try:
            text = content

            # 1) Turn literal "\n"/"\r" into real control characters
            text = text.replace("\\n", "\n").replace("\\r", "\r")

            # 2) Replace \xHH escape sequences with their character equivalents
            def _hex_repl(match: re.Match) -> str:
                value = int(match.group(1), 16)
                return chr(value)

            text = re.sub(r"\\x([0-9A-Fa-f]{2})", _hex_repl, text)

            # 3) Encode everything using the printer's code page
            payload = text.encode(encoding, errors="replace")

            # 4) Prefix ESC t n to set the printer code page
            prefix = PrintProcessor._code_page_command(encoding)
            return (prefix + payload if prefix else payload), text
        except LookupError as exc:  # Unknown codec
            raise PrinterError(f"Code page no soportada: {encoding}") from exc
        except Exception as exc:  # noqa: BLE001
            raise PrinterError("No se pudo decodificar raw_text") from exc

    @staticmethod
    def _decode_zpl(content: str, code_page: Optional[str] = None) -> tuple[bytes, str]:
        r"""Decode ZPL text preserving Zebra-friendly single-byte encodings."""

        encoding = (code_page or "latin-1").lower()
        try:
            text = content.strip()

            if "^XA" not in text and "^XZ" not in text:
                compact = re.sub(r"\s+", "", text)
                try:
                    decoded = base64.b64decode(compact, validate=True)
                    text = decoded.decode(encoding)
                except Exception:
                    text = content.strip()

            text = text.replace("\\n", "\n").replace("\\r", "\r")

            def _hex_repl(match: re.Match) -> str:
                value = int(match.group(1), 16)
                return chr(value)

            text = re.sub(r"\\x([0-9A-Fa-f]{2})", _hex_repl, text)

            if "^XA" not in text and "~JA" not in text and "^XZ" not in text:
                raise PrinterError("El contenido ZPL no parece válido: falta ^XA/^XZ")

            if "^XZ" in text and not text.endswith(("\n", "\r")):
                text += "\n"

            payload = text.encode(encoding, errors="strict")
            return payload, text
        except LookupError as exc:
            raise PrinterError(f"Code page no soportada para zpl: {encoding}") from exc
        except UnicodeEncodeError as exc:
            raise PrinterError(
                f"El ZPL contiene caracteres no soportados por la codificación {encoding}"
            ) from exc

    @staticmethod
    def _code_page_command(encoding: str) -> bytes:
        """Return the ESC t n sequence for common code pages if known.

        The indexes match the typical ESC/POS tables shown by most thermal
        printers (0=PC437, 2=PC850, 6=Windows-1252, 8=PC852, 9=PC858, etc.).
        """

        mapping = {
            "cp437": 0,
            "437": 0,
            "cp850": 2,
            "850": 2,
            "cp860": 3,
            "860": 3,
            "cp863": 4,
            "863": 4,
            "cp865": 5,
            "865": 5,
            "cp1252": 6,
            "windows-1252": 6,
            "latin-1": 6,
            "iso-8859-1": 6,
            "cp866": 7,
            "866": 7,
            "cp852": 8,
            "852": 8,
            "cp858": 9,
            "858": 9,
        }
        if encoding not in mapping:
            return b""
        return bytes([0x1B, 0x74, mapping[encoding]])

    @staticmethod
    def _send_to_printer(
        payload: bytes,
        host: Optional[str],
        port: Optional[int],
        *,
        job_id: Optional[str] = None,
        native_pdf: bool = False,
    ) -> None:
        target_host = host or "127.0.0.1"
        target_port = port or 9100
        payload_size = len(payload)
        send_lock = _get_send_lock(target_host, target_port)

        try:
            with send_lock:
                with socket.create_connection((target_host, target_port), timeout=30 if native_pdf else 10) as sock:
                    if native_pdf:
                        sock.sendall(payload)
                    else:
                        # Pace small chunks for thermal adapters with limited buffers.
                        view = memoryview(payload)
                        for offset in range(0, payload_size, 4096):
                            if offset:
                                time.sleep(0.002)
                            sock.sendall(view[offset:offset + 4096])
        except OSError as exc:
            raise PrinterError(
                f"No se pudo enviar el trabajo a {target_host}:{target_port}: {exc}"
            ) from exc

        logging.info(
            "Job %s sent to %s:%s (%d bytes)",
            job_id or "-",
            target_host,
            target_port,
            payload_size,
            extra={"activity_summary": f"Impresión enviada a {target_host}:{target_port}"},
        )

    def _simulate_output(
        self,
        job: PrintJob,
        payload: bytes,
        preview: dict,
        job_id: str,
        payload_hash: str,
    ) -> dict:
        jobs_dir = CONFIG_DIR / "simulated_jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        safe_job_id = job_id.replace(":", "-")
        base = jobs_dir / f"job-{safe_job_id}"

        payload_path = base.with_suffix(".pdf" if preview.get("pdf") else ".bin")
        payload_path.write_bytes(payload)

        summary_lines = [
            f"Job: {job_id}",
            f"Modo: {job.mode}",
            f"Bytes: {len(payload)}",
            f"sha256: {payload_hash}",
        ]

        inline_preview: dict = {
            "job_id": job_id,
            "payload_sha256": payload_hash,
            "payload_path": str(payload_path),
        }

        if job.printer_name:
            summary_lines.append(f"Impresora: {job.printer_name}")
            inline_preview["printer"] = job.printer_name
        else:
            summary_lines.append(f"Host: {job.printer_host or self.default_host}")
            summary_lines.append(f"Puerto: {job.printer_port or self.default_port}")
            inline_preview["host"] = job.printer_host or self.default_host
            inline_preview["port"] = job.printer_port or self.default_port

        if "text" in preview:
            text_path = base.with_suffix(".txt")
            text_path.write_text(preview["text"], encoding="utf-8", newline="")
            summary_lines.append(f"Vista previa texto: {text_path}")
            inline_preview["text"] = preview["text"]
            inline_preview["encoding"] = preview["encoding"]
        if "hex" in preview:
            hex_path = base.with_suffix(".hex")
            hex_path.write_text(preview["hex"], encoding="utf-8")
            summary_lines.append(f"Hex dump: {hex_path}")
            inline_preview["hex"] = preview["hex"]
        if "html" in preview:
            html_path = base.with_suffix(".html")
            html_path.write_text(preview["html"], encoding="utf-8")
            summary_lines.append(f"HTML recibido: {html_path}")
            inline_preview["html"] = preview["html"]
        if "image" in preview:
            image_path = base.with_suffix(".png")
            try:
                preview["image"].save(image_path)
                summary_lines.append(f"Previsualizacion: {image_path}")
                buffer = io.BytesIO()
                preview["image"].save(buffer, format="PNG")
                inline_preview["image_base64"] = base64.b64encode(buffer.getvalue()).decode(
                    "ascii"
                )
            except Exception as exc:  # noqa: BLE001
                logging.warning("No se pudo guardar la vista previa de imagen: %s", exc)

        summary = " | ".join(summary_lines)
        logging.info(
            "Trabajo simulado guardado en %s (%s)", payload_path, summary,
            extra={"activity_summary": f"Simulación guardada · {job.mode.upper()}"},
        )
        return inline_preview
