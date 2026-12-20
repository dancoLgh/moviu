# Moviu Print Server

> Impresion local para aplicaciones web, sin convertir la configuracion en otro proyecto.

[![Latest release](https://img.shields.io/github/v/release/dancoLgh/moviu?style=flat-square&color=2d6cdf)](https://github.com/dancoLgh/moviu/releases/latest)
[![GitHub Pages](https://img.shields.io/badge/web-GitHub%20Pages-08cfe8?style=flat-square)](https://dancolgh.github.io/moviu/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-32c36c?style=flat-square)](LICENSE)
[![Vibe coded](https://img.shields.io/badge/built%20with-100%25%20vibe%20coding-7c8cff?style=flat-square)](#100-vibe-coding)

Moviu Print Server conecta aplicaciones web con impresoras locales o de red mediante una API HTTPS. Imprime tickets, documentos, códigos y etiquetas desde Windows o Linux.

[Conocer Moviu](https://dancolgh.github.io/moviu/) · [Descargar](https://github.com/dancoLgh/moviu/releases/latest) · [Integrar la API](docs/API_INTEGRACION.md) · [Ver cambios](CHANGELOG.md)

## Por que existe

Moviu nacio de una necesidad concreta: imprimir desde una aplicacion web no deberia exigir una instalacion pesada ni una configuracion de certificados dificil de repetir y mantener.

Frente a alternativas como QZ Tray o JSPrintManager, Moviu propone una ruta enfocada para proyectos que buscan algo directo: instalar una aplicacion, elegir una impresora, iniciar el servicio y consumir una API local. No intenta reemplazar todas las capacidades de esas plataformas; prioriza una experiencia pequena, comprensible y facil de operar.

## Que ofrece

- Aplicacion de escritorio para configurar y supervisar el servidor.
- Asistente inicial con plantillas de configuración para Odoo y ChePos, ampliables por la comunidad.
- API REST local protegida mediante `X-API-Key`.
- Impresión con o sin API key, tanto desde este equipo como desde la red local.
- Modo fácil con estado, botón grande para iniciar o detener, IP copiable y actividad reciente.
- HTTPS con generacion, exportacion e instalacion guiada de una CA local.
- Impresoras de red por TCP e impresoras instaladas en Windows.
- Puente TCP a USB integrado para impresoras locales.
- Descubrimiento mDNS/DNS-SD mediante Bonjour o Avahi.
- Modo de simulacion con vistas previas para desarrollar sin gastar papel.
- Actualizaciones automáticas al abrir Moviu, con descargas públicas, verificación SHA-256 y prueba de arranque.

## Descarga rapida

| Plataforma | Descarga | Notas |
|---|---|---|
| Windows x86-64 | [Descargar `.exe`](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Windows-x86_64.exe) | Experiencia principal; incluye impresoras del sistema y puente USB |
| Linux x86-64 | [Descargar binario](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Linux-x86_64) | Interfaz grafica, impresion de red y simulacion |
| Codigo fuente | [Ver releases](https://github.com/dancoLgh/moviu/releases) | Archivos `.zip` y `.tar.gz` generados por GitHub |

Consulta la [guia de instalacion](docs/INSTALLATION.md) para el primer inicio, certificados, ejecucion desde codigo y empaquetado.

## Tres pasos

1. Instala Moviu. Para USB en Windows, elige **Odoo** o **ChePos** y selecciona la impresora. Para una impresora de red o Linux, elige **Configuración manual**.
2. En **Modo avanzado → Conexión**, revisa el acceso y copia la URL HTTPS y, si corresponde, la API key.
3. Si el servidor está detenido, inícialo en **Inicio**. Envía el trabajo desde tu aplicación.

```bash
curl -k -X POST "https://127.0.0.1:9000/api/print" \
  -H "X-API-Key: $MOVIU_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "mode": "html",
    "content": "<h1>Pedido #1042</h1><p>Listo para retirar</p>",
    "printer": {"host": "192.168.1.50", "port": 9100}
  }'
```

En desarrollo puedes agregar `"simulate": true` para generar una vista previa sin enviar el trabajo a una impresora fisica.

Las [plantillas](docs/CONFIGURATION_TEMPLATES.md) inician el puente USB y el servidor al finalizar el asistente y cada vez que abres Moviu. **Odoo** permite imprimir en este equipo sin clave o compartir en la red local con o sin clave. **ChePos** usa este equipo sin clave.

En **Conexión → Red**, elige **Solo este equipo** (`127.0.0.1`) o **Red local** (`0.0.0.0`). El puente USB y el portal de certificados respetan ese alcance.

Para imprimir sin clave, activa **Permitir impresión sin API key** en **Conexión → API key**. Úsalo solo en redes privadas y de confianza. Los clientes omiten `X-API-Key` y deben confiar en la CA de HTTPS. Desactivar la opción vuelve a exigir la clave existente y conserva el alcance.

Consulta la [configuración paso a paso](docs/INSTALLATION.md#imprimir-sin-api-key-desde-este-equipo) y los [ejemplos sin clave para cURL, Python y JavaScript](docs/API_INTEGRACION.md#ejemplos-sin-api-key). En modo **Solo este equipo**, el navegador que envía la impresión debe estar en el equipo de Moviu; en **Red local** también puede estar en otro dispositivo de la LAN.

## Modo fácil y avanzado

En **Modo fácil** puedes iniciar o detener el servidor, copiar la IP con o sin puerto y consultar la actividad reciente. Pulsa **Modo avanzado** para acceder a todos los ajustes.

| Sección | Qué puedes hacer |
|---|---|
| **Inicio** | Iniciar o detener el servidor y revisar la cola de impresión. |
| **Actividad** | Revisar los registros y abrir las simulaciones. |
| **Impresoras** | Configurar el destino, el papel, el corte y el puente USB. Abrir la carpeta de simulaciones. |
| **Conexión** | Configurar la red, la API key, los certificados y el firewall. |
| **Configuración** | Elegir la vista inicial y el tema, repetir el asistente de plantillas y buscar actualizaciones. |
| **Ayuda** | Conectar una impresora, preparar los equipos cliente y abrir ejemplos de impresión. |

El botón **Modo fácil** permite volver. Para guardar la vista inicial, ve a **Configuración → Inicio → Al abrir Moviu**. Odoo y ChePos abren el modo fácil. Las instalaciones anteriores conservan el modo avanzado al actualizar.

La aplicación y la [web de Moviu](https://dancolgh.github.io/moviu/) siguen el tema del sistema por defecto. Elige **Claro** u **Oscuro** en la barra superior para fijar el tema y **Sistema** para volver al cambio automático. La aplicación y cada navegador recuerdan su elección por separado.

Si se traba la impresión, abre **Cola de impresión** en cualquiera de los dos modos. Puedes [quitar solo los trabajos con error o limpiar y reiniciar el servicio](docs/INSTALLATION.md#cola-de-impresión) en Windows y en Linux con CUPS.

## Modos de impresión

| Modo | Uso principal | Destino |
|---|---|---|
| `ticket` | Comprobante JSON con artículos, importes, total y QR opcional | Térmica ESC/POS |
| `text` | Texto literal con espacios y columnas, con soporte para ñ y ₲ | Térmica ESC/POS |
| `html` | Texto extraído de HTML sencillo | Térmica ESC/POS |
| `qr` | Texto o enlace convertido en QR | Térmica ESC/POS |
| `barcode` | Code 128, Code 39, EAN-13, EAN-8 o UPC-A | Térmica ESC/POS |
| `image` | Imágenes como PNG, JPEG, WebP, AVIF, GIF, TIFF o BMP | Térmica ESC/POS |
| `svg` | Logotipos y gráficos vectoriales estáticos | Térmica ESC/POS |
| `pdf` | Documentos ajustados al ancho del rollo, hojas o PDF nativo | Térmica, controlador de Windows o equipo con soporte PDF |
| `raw` | Bytes en hexadecimal o base64 | Equipo compatible con los comandos |
| `raw_text` | Texto con escapes y página de códigos seleccionable | Térmica ESC/POS |
| `hybrid` | Imagen de cabecera seguida de comandos | Térmica ESC/POS |
| `zpl`, `tspl`, `epl`, `cpcl` | Etiquetas en ZPL, TSPL/TSPL2, EPL2 o CPCL | Equipo compatible con ese lenguaje |

`GET /api/formats` devuelve los modos de la versión instalada, las simbologías de barras y el ancho de impresión en puntos. Para las etiquetas, verifica el lenguaje que admite tu impresora.

La [guía de integración](docs/API_INTEGRACION.md) incluye ejemplos listos para simular, los límites y las respuestas de cada modo.

## Arquitectura

```mermaid
flowchart LR
    A[Aplicacion web] -->|HTTPS| B[Moviu Print Server]
    B --> C[Impresora de red]
    B --> D[Impresora del sistema]
    B --> E[Puente TCP a USB]
    B --> F[Simulacion local]
```

Moviu se ejecuta en la misma red que las impresoras. La aplicacion web envia trabajos a la API local y Moviu se ocupa de renderizar, adaptar y enrutar el contenido.

La autenticación y el alcance son independientes: puedes exigir API key o desactivarla tanto para uso en este equipo como para la red local. Las plantillas locales comienzan sin clave. La impresora de destino puede ser local o de red.

## Seguridad y certificados

- Cada instalacion genera una API key local que puede regenerarse.
- La comunicacion usa HTTPS con una CA creada por Moviu.
- La interfaz permite exportar esa CA para instalarla en los dispositivos cliente.
- El portal público usa HTTP en `http://<host>:<puerto-HTTPS + 1>/certificado`. En modo LAN, con la API en `https://192.168.1.20:9000`, la guía queda en `http://192.168.1.20:9001/certificado`; en modo **Solo este equipo**, se abre desde el mismo equipo en `http://127.0.0.1:9001/certificado`.
- El listener HTTP solo expone la guia y la descarga de la CA; la API de impresion permanece exclusivamente en HTTPS.
- Los certificados y la configuracion permanecen en `~/.moviu_printer/`.
- El servicio esta pensado para redes locales confiables, no para exposicion directa a Internet.

Moviu no elimina el modelo de confianza de HTTPS; simplifica su generacion y administracion para que la puesta en marcha sea repetible.

En **Conexión → Certificados**, pulsa **Abrir portal de instalación** para comparar la huella SHA-256 local con la del portal.

En **Conexión → Firewall**, **Habilitar acceso en la red local** abre los puertos de la API HTTPS, del portal HTTP y del puente USB si está habilitado. Las reglas usan `LocalSubnet` en Windows y las subredes IPv4 conectadas mediante UFW o firewalld en Linux. El puerto de una impresora remota queda fuera porque la conexión es saliente.

## 100% vibe coding

Moviu fue creado completamente mediante **vibe coding**. El proyecto comenzo con un problema real y evoluciono a traves de iteraciones asistidas por inteligencia artificial, pruebas practicas y ajustes sobre impresoras y flujos concretos.

Esto forma parte de la identidad del proyecto: demostrar que una necesidad operativa puede convertirse en una herramienta abierta y util combinando criterio humano, experimentacion y asistencia de IA. El codigo, sus decisiones y sus limitaciones permanecen visibles para que cualquiera pueda revisarlos y mejorarlos.

## Desarrollo local

```bash
git clone https://github.com/dancoLgh/moviu.git
cd moviu
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Para ejecutar las pruebas:

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests
```

## Publicar una versión

Para publicar, actualiza `VERSION` en `moviu_server/config.py`, `CHANGELOG.md`, `site/index.html` y `site/version.txt`. Una rama como `codex/release-v1.12.1` permite probar los dos ejecutables sin publicarlos. Usa la misma versión en la etiqueta de Git.

```bash
git tag v1.12.1
git push origin v1.12.1
```

GitHub Actions ejecuta las pruebas, compila Windows y Linux, genera las notas de la release y publica ambos binarios. Si alguna prueba o compilacion falla, la release no se crea.

## Documentacion

- [Instalacion y distribucion](docs/INSTALLATION.md)
- [Imprimir desde otro equipo de la red local](docs/RED_LOCAL.md) · [Guía ilustrada en PDF](docs/Moviu_Impresion_en_Red_Local.pdf)
- [Integracion completa de la API](docs/API_INTEGRACION.md)
- [Descubrimiento mDNS/DNS-SD](docs/DISCOVERY.md)
- [Puente TCP a USB](tcp_usb_bridge/README.md)
- [Historial de cambios](CHANGELOG.md)
- [Releases publicados](https://github.com/dancoLgh/moviu/releases)

## Licencia

Distribuido bajo la [licencia MIT](LICENSE). Las fuentes Noto y las bibliotecas de códigos conservan sus [licencias de fuentes](moviu_server/assets/Noto-LICENSE.txt) y [licencias de bibliotecas](moviu_server/assets/Code-LICENSES.txt).
