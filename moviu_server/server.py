"""FastAPI app that exposes the local printing API."""

from __future__ import annotations

import ipaddress
import logging
from pathlib import Path
from typing import Literal, Optional, get_args

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .certificate_portal import render_certificate_portal
from .certs import ca_certificate_path, certificate_sha256_fingerprint
from .codes import BARCODE_TYPES
from .config import AppConfig, VERSION
from .documents import DocumentError, decode_pdf_data
from .network_access import is_local_network_bind
from .printer import PrintJob, PrintMode, PrintProcessor, PrinterError
from .usb_bridge import discover_printers
from .system_printer import (
    pdf_paper_options,
    print_pdf_to_system_printer,
    print_pdf_raw_to_printer,
    SystemPrinterError,
)
from .mdns import discover_moviu_servers

LOGGER = logging.getLogger(__name__)


def certificate_http_port(api_port: int) -> int:
    """Return the dedicated HTTP bootstrap port next to the HTTPS API port."""

    if not 1 <= api_port < 65535:
        raise ValueError("El puerto HTTPS debe estar entre 1 y 65534")
    return api_port + 1


def _register_certificate_routes(app: FastAPI, config: AppConfig) -> None:
    @app.get("/certificado", response_class=HTMLResponse, include_in_schema=False)
    def certificate_portal(request: Request) -> HTMLResponse:
        ca_path = ca_certificate_path(Path(config.ssl_cert_path))
        fingerprint = certificate_sha256_fingerprint(ca_path) if ca_path.is_file() else None
        content = render_certificate_portal(
            server_url=str(request.base_url).rstrip("/"),
            download_url="/certificado/descargar",
            fingerprint=fingerprint,
        )
        return HTMLResponse(
            content,
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/certificado/descargar", include_in_schema=False)
    def download_ca_certificate() -> FileResponse:
        ca_path = ca_certificate_path(Path(config.ssl_cert_path))
        if not ca_path.is_file():
            raise HTTPException(status_code=404, detail="El certificado CA todavía no fue generado")
        return FileResponse(
            ca_path,
            media_type="application/x-x509-ca-cert",
            filename="moviu-ca.crt",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )


def create_certificate_api(config: AppConfig) -> FastAPI:
    """Create the isolated HTTP app used only to bootstrap certificate trust."""

    app = FastAPI(
        title="Moviu Certificate Portal",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    _register_certificate_routes(app, config)
    return app


class PrinterSettings(BaseModel):
    host: Optional[str] = Field(None, description="Host/IP del printer (para impresoras de red)")
    port: Optional[int] = Field(None, description="Puerto TCP del printer (para impresoras de red)")
    name: Optional[str] = Field(None, description="Nombre de la impresora instalada en Windows")


class PrintRequest(BaseModel):
    mode: PrintMode = Field("html", description="Formato del trabajo. Consulta GET /api/formats.")
    content: str | dict = Field(
        ..., description="Texto o archivo codificado. ticket, barcode e hybrid aceptan un objeto JSON."
    )
    printer: Optional[PrinterSettings] = None
    code_page: Optional[str] = Field(
        None,
        description="Codificación de raw_text o etiquetas. Ejemplos: cp850, cp858, cp1252, latin-1",
    )
    dpi: int = Field(
        150,
        ge=72,
        le=600,
        description="DPI para renderizado de PDF en impresora local (72-600). Mayor = mejor calidad."
    )
    paper_size: Optional[str] = Field(
        None,
        description="Tamaño de hoja para PDF local (A4, Letter, Legal, A5, etc. o código DMPAPER numérico)"
    )
    orientation: Optional[Literal['portrait', 'landscape']] = Field(
        None,
        description="Orientación de hoja para PDF local: portrait (vertical) o landscape (horizontal). "
                    "Si se omite, conserva la configuración de la impresora.",
    )
    paper_width_mm: Optional[float] = Field(
        None,
        gt=0,
        le=2000,
        description="Ancho de hoja personalizado en mm para PDF local (requiere paper_height_mm)",
    )
    paper_height_mm: Optional[float] = Field(
        None,
        gt=0,
        le=2000,
        description="Alto de hoja personalizado en mm para PDF local (requiere paper_width_mm)",
    )
    raw_mode: bool = Field(
        False,
        description="Enviar el PDF directamente a la impresora. Requiere soporte PDF nativo."
    )
    simulate: Optional[bool] = Field(
        None, description="Simular el trabajo sin enviarlo a una impresora"
    )
    gamma: Optional[int] = Field(
        None, ge=200, le=1000, description="Ajuste de oscuridad 200 (claro) a 1000 (muy oscuro). Default: 500"
    )
    cut_margin_lines: Optional[int] = Field(
        None,
        ge=0,
        le=20,
        description="Líneas de avance antes del corte generado por Moviu para contenido térmico rasterizado.",
    )


class PrintResponse(BaseModel):
    status: str
    job_id: Optional[str] = Field(None, description="Identificador del trabajo para trazabilidad")
    host: Optional[str] = None
    port: Optional[int] = None
    bytes: Optional[int] = None
    printer: Optional[str] = Field(None, description="Nombre de la impresora instalada en Windows")
    pages: Optional[int] = Field(None, description="Paginas impresas (para modo pdf)")
    paper_size: Optional[str] = Field(None, description="Tamano de hoja aplicado (para modo pdf)")
    orientation: Optional[str] = Field(None, description="Orientación de hoja aplicada (para modo pdf)")
    paper_width_mm: Optional[float] = Field(None, description="Ancho de hoja aplicado en mm (para modo pdf)")
    paper_height_mm: Optional[float] = Field(None, description="Alto de hoja aplicado en mm (para modo pdf)")
    message: Optional[str] = Field(None, description="Mensaje descriptivo")
    preview: Optional[dict] = Field(None, description="Vista previa del trabajo si aplica")


def create_api(config: AppConfig) -> FastAPI:
    # Capture the mode for this listener; settings changes require a restart.
    allow_without_api_key = config.allow_without_api_key
    local_only = not is_local_network_bind(config.bind_host)
    processor = PrintProcessor(
        config.printer_host,
        config.printer_port,
        width=config.printer_width,
        gamma=config.printer_gamma,
        cut_margin_lines=config.cut_margin_lines,
        simulate=config.simulate_printer,
    )

    app = FastAPI(title="Moviu Print Server", version=VERSION)

    # ------------------------------------------------------------------
    # CORS: permitir aplicaciones web de cualquier origen, sin cookies.
    # ------------------------------------------------------------------
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],      # permitir todos los orígenes
        allow_credentials=False,  # obligatorio si usamos "*"
        allow_methods=["*"],      # permite OPTIONS, GET, POST, etc.
        allow_headers=["*"],      # permite X-API-Key y demás headers
    )

    def require_api_key(
        request: Request,
        x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    ) -> None:
        if allow_without_api_key and not local_only:
            return
        if allow_without_api_key:
            try:
                peer = ipaddress.ip_address(request.client.host) if request.client else None
            except ValueError:
                peer = None
            if peer is None or not peer.is_loopback:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="El modo sin API key solo permite conexiones desde este equipo",
                )
            return
        if x_api_key != config.api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key inválida",
            )

    # Preflight explícito (opcional pero ayuda a que el navegador esté feliz)
    @app.options("/api/print")
    def options_print() -> dict:
        return {"status": "ok"}

    @app.post("/api/print", response_model=PrintResponse)
    def print_endpoint(
        request: PrintRequest,
        _: None = Depends(require_api_key),
    ) -> PrintResponse:
        printer_name = request.printer.name if request.printer else None
        printer_host = request.printer.host if request.printer else None
        printer_port = request.printer.port if request.printer else None
        has_explicit_network_target = bool(request.printer and (printer_host or printer_port))
        default_local_printer = (
            config.usb_bridge_printer
            if config.usb_bridge_enabled and config.usb_bridge_printer
            else None
        )

        # Resolve simulation before any driver or network call, including native PDF.
        simulate = config.simulate_printer if request.simulate is None else request.simulate
        if request.mode == "pdf" and printer_name and not simulate:
            try:
                data = decode_pdf_data(request.content)
                if request.raw_mode:
                    result = print_pdf_raw_to_printer(data, printer_name)
                else:
                    result = print_pdf_to_system_printer(
                        data,
                        printer_name,
                        dpi=request.dpi,
                        paper_size=request.paper_size,
                        paper_width_mm=request.paper_width_mm,
                        paper_height_mm=request.paper_height_mm,
                        orientation=request.orientation,
                    )
            except (DocumentError, SystemPrinterError) as exc:
                LOGGER.warning("No se pudo imprimir el PDF: %s", exc)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return PrintResponse(**result)

        local = printer_name or (None if has_explicit_network_target else default_local_printer)
        job = PrintJob(
            mode=request.mode,
            content=request.content,
            printer_host="" if local else (printer_host or config.printer_host),
            printer_port=0 if local else (printer_port or config.printer_port),
            printer_name=local,
            code_page=request.code_page,
            gamma=request.gamma,
            cut_margin_lines=request.cut_margin_lines,
            # A default USB bridge remains a thermal destination. PDF-native
            # output is selected by an explicit queue or a network RAW job.
            native_pdf=request.mode == "pdf" and bool(printer_name or (request.raw_mode and not local)),
        )
        try:
            paper = {}
            if simulate and request.mode == "pdf" and printer_name and not request.raw_mode:
                paper = pdf_paper_options(
                    request.paper_size, request.paper_width_mm, request.paper_height_mm, request.orientation
                )
            result = processor.process(job, simulate_override=simulate)
            result.update(paper)
        except (PrinterError, SystemPrinterError) as exc:
            LOGGER.warning("No se pudo imprimir el trabajo: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return PrintResponse(**result)

    @app.get("/api/formats")
    def formats(_: None = Depends(require_api_key)) -> dict:
        """Return the server's formats, independently of the attached device."""
        return {
            "version": VERSION,
            "modes": get_args(PrintMode),
            "barcode_types": BARCODE_TYPES,
            "width_dots": processor.width,
        }

    @app.get("/api/health")
    def health(_: None = Depends(require_api_key)) -> dict:
        return {"status": "ok"}

    @app.get("/api/printers")
    def list_printers(_: None = Depends(require_api_key)) -> dict:
        """Lista las impresoras instaladas en el sistema local."""
        printers = discover_printers()
        return {"printers": printers, "count": len(printers)}

    @app.get("/api/discover")
    def discover_services(
        timeout: float = 3.0,
    ) -> dict:
        """Descubre servidores Moviu Print Server en la red local via mDNS.

        Este endpoint no requiere autenticación para permitir el descubrimiento
        de servicios antes de conocer la API key.

        Args:
            timeout: Segundos a esperar para el descubrimiento (default: 3.0)
        """
        servers = discover_moviu_servers(timeout=timeout)
        return {"servers": servers, "count": len(servers)}

    return app
