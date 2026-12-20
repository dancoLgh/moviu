# Integración de la API - Moviu Print Server

## Resumen rápido

Moviu 1.12.1 recibe trabajos por HTTPS. Consulta `GET /api/formats` para saber qué admite el servidor y envía el trabajo a `POST /api/print` como JSON. Empieza con `"simulate": true` para revisar el resultado sin imprimir.

| Necesidad | Modo |
|---|---|
| Tique con artículos, importes y QR opcional | `ticket` |
| Texto preformateado o contenido HTML sencillo | `text`, `html` |
| Imágenes, vectores o documentos | `image`, `svg`, `pdf` |
| Código QR o código de barras lineal | `qr`, `barcode` |
| Comandos para una impresora de etiquetas | `zpl`, `tspl`, `epl`, `cpcl` |
| Bytes, texto con comandos o imagen seguida de comandos | `raw`, `raw_text`, `hybrid` |

La versión 1.11.0 incorpora `text`, `ticket`, `svg`, `qr`, `barcode`, `tspl`, `epl` y `cpcl`. Los siete modos anteriores conservan sus nombres.

## Requisitos

- Para preparar el servidor y una PC cliente, sigue la [guía de impresión en red local](RED_LOCAL.md), con [capturas y pasos señalados en PDF](Moviu_Impresion_en_Red_Local.pdf).
- Para conectar desde el equipo de Moviu, utiliza `https://127.0.0.1:9000`. Para conectar por LAN, utiliza la IP real de ese equipo y habilita el acceso de red con API key.
- El servidor genera una CA local (`ca_cert.pem`) y firma con ella el certificado HTTPS. Instala esa CA en cada equipo cliente para confiar en la conexión.
- Moviu guarda la API key en el archivo de configuración (`~/.moviu_printer/config.json`).

## Autenticación

- Por defecto, incluye la cabecera `X-API-Key: <API_KEY>` en las llamadas a `/api/`. El descubrimiento y las solicitudes `OPTIONS` son públicos.
- El portal auxiliar `http://<host>:<puerto-api+1>/certificado` y su descarga de CA son públicos para permitir la instalación inicial. Nunca exponen claves privadas.
- Si la clave es inválida, la API devuelve `401 Unauthorized`.

### Impresión sin API key

En **Conexión → Red**, elige **Solo este equipo** (`host: "127.0.0.1"`) o **Red local** (`host: "0.0.0.0"`). La API HTTPS, el portal HTTP y el puente USB respetan ese alcance. En **Conexión → API key**, activa **Permitir impresión sin API key**. Se guarda como `allow_without_api_key: true` y conserva el alcance. Usa esta opción solo en redes privadas y de confianza. Los servicios activos se reinician cuando cambia el modo de acceso.

En este modo, `/api/print`, `/api/formats`, `/api/health` y `/api/printers` no requieren `X-API-Key`. Con **Solo este equipo**, el cliente debe conectarse por loopback y la API rechaza con `403` cualquier cliente remoto que alcance esos endpoints. Las cabeceras de proxy no cambian esa comprobación. Con **Red local**, otros dispositivos pueden conectarse sin clave usando la IP real del equipo, por ejemplo `https://192.168.1.20:9000`, y el servidor se anuncia por mDNS. Habilita el firewall de la LAN si hace falta.

```bash
curl --cacert "$HOME/.moviu_printer/ca_cert.pem" -X POST "https://127.0.0.1:9000/api/print" \
  -H "Content-Type: application/json" \
  -d '{"mode":"raw_text","content":"Prueba local sin API key","simulate":true}'
```

HTTPS y la configuración de la impresora de destino siguen vigentes. Desactivar la opción vuelve a exigir la clave existente. Si eliges **Red local**, puedes habilitar el acceso desde **Conexión → Firewall**.

| Modo | Cliente | URL de ejemplo | `X-API-Key` |
|---|---|---|---|
| Sin clave, local | Programa o navegador en el equipo de Moviu | `https://127.0.0.1:9000` | Omitido |
| Sin clave, LAN | Dispositivo de la red local | `https://192.168.1.100:9000` | Omitido |
| Con clave, local | Programa o navegador en el equipo de Moviu | `https://127.0.0.1:9000` | Obligatorio |
| Con clave, LAN | Dispositivo de la red local | `https://192.168.1.100:9000` | Obligatorio |

`127.0.0.1` siempre se refiere al equipo que envía la solicitud. Si eliges **Solo este equipo**, el navegador o backend que llama a la API debe ejecutarse en el equipo de Moviu. La página web puede estar alojada en otro servidor.

---

## Esquemas JSON

### PrinterSettings

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `host` | string | Dirección de la impresora de red o del puente TCP → USB |
| `port` | int | Puerto TCP. Si se omite, se usa el configurado en Moviu, normalmente `9100` |
| `name` | string | Nombre exacto de la impresora instalada en Windows, obtenido con `GET /api/printers` |

Elige un destino por trabajo. Si indicas `printer.name`, tiene prioridad sobre `host` y `port`. Windows usa la cola RAW para todos los modos salvo el PDF renderizado con su controlador. En Linux, el envío físico se hace por TCP y el envío por nombre se simula.

Si indicas solo `host` o solo `port`, el otro valor se toma de la configuración de red. Al omitir el destino, Moviu usa la impresora del puente USB si está habilitado y tiene una impresora seleccionada. En los demás casos usa el host y puerto configurados.

### PrintRequest

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `mode` | string | Uno de los modos devueltos por `GET /api/formats`. Si se omite, se usa `html` |
| `content` | string u objeto | Obligatorio. `ticket` y `barcode` requieren un objeto. `hybrid` acepta un objeto o su representación JSON. Los demás modos requieren una cadena |
| `printer` | PrinterSettings | Destino opcional |
| `simulate` | bool | `true` simula y `false` solicita impresión real. Al omitirlo se aplica la configuración de Moviu |
| `code_page` | string | Codificación de `raw_text` y los modos de etiquetas |
| `gamma` | int | Oscuridad de la impresión térmica, de 200 a 1000. La configuración inicial es 500 |
| `cut_margin_lines` | int | Líneas de avance antes del corte automático, de 0 a 20. La configuración inicial es 2 |
| `raw_mode` | bool | Solo para PDF. `true` envía el PDF original por TCP o a una cola explícita con soporte PDF nativo. El puente USB predeterminado siempre usa el formato térmico. Por defecto es `false` |
| `dpi` | int | Resolución para PDF con el controlador de Windows, de 72 a 600. Por defecto es 150 |
| `paper_size` | string | Tamaño de hoja para PDF con el controlador de Windows, por ejemplo `A5` o `Letter` |
| `orientation` | string | `portrait` o `landscape` para PDF con el controlador de Windows. Al omitirlo se conserva la orientación de la impresora |
| `paper_width_mm`, `paper_height_mm` | float | Ancho y alto personalizados, mayores que 0 y de hasta 2000 mm cada uno. Se envían juntos, sin `paper_size` |

Moviu genera un corte al final de `html`, `text`, `ticket`, `image`, `svg`, `qr`, `barcode` y PDF térmico. `cut_margin_lines: 0` mantiene el corte sin avance adicional. Para cambiar el valor global, usa **Impresoras → Papel y corte → Margen de corte**. En `raw`, `raw_text`, `hybrid` y etiquetas, el cliente controla el corte mediante sus propios comandos.

### PrintResponse

Los campos opcionales pueden ser `null` según el destino y el modo.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `status` | string | `sent` indica que se envió el trabajo. `simulated` indica que se simuló |
| `job_id` | string | Identificador del trabajo cuando está disponible |
| `host`, `port` | string, int | Destino TCP |
| `printer` | string | Nombre de la impresora local |
| `bytes` | int | Tamaño en bytes del trabajo preparado |
| `pages` | int | Páginas del PDF para el controlador de Windows, también en simulación |
| `paper_size`, `orientation` | string | Tamaño y orientación solicitados para PDF local |
| `paper_width_mm`, `paper_height_mm` | float | Medidas personalizadas del papel en mm |
| `message` | string | Mensaje descriptivo |
| `preview` | objeto | [Archivos y vista previa de la simulación](#simulación-y-previsualización) |

---

## Endpoints

### OPTIONS /api/print

Admite la comprobación previa de CORS. Una consulta `OPTIONS` simple devuelve `200` con `{"status": "ok"}`.

### POST /api/print

Envía un `PrintRequest` con `Content-Type: application/json` y la cabecera `X-API-Key` si está activada. Si el trabajo se acepta, recibes `200` con un `PrintResponse`. Consulta [Errores comunes](#errores-comunes) si falla la solicitud.

### GET /api/formats

Usa la misma autenticación que `POST /api/print`. Devuelve la versión de Moviu, los modos disponibles, los tipos de código de barras y el ancho configurado en puntos. La compatibilidad física depende del modelo de impresora y su lenguaje.

```bash
curl --cacert "$HOME/.moviu_printer/ca_cert.pem" \
  -H "X-API-Key: $API_KEY" "https://127.0.0.1:9000/api/formats"
```

```json
{
  "version": "1.12.1",
  "modes": [
    "html", "image", "pdf", "raw", "raw_text", "zpl", "hybrid",
    "text", "ticket", "svg", "qr", "barcode", "tspl", "epl", "cpcl"
  ],
  "barcode_types": ["code128", "code39", "ean13", "ean8", "upca"],
  "width_dots": 576
}
```

### GET /api/health

Comprueba el estado del servidor con la misma autenticación que `POST /api/print`. Si está activo, devuelve `200` con `{"status": "ok"}`.

### GET /api/printers

Lista las impresoras instaladas en Windows con la misma autenticación que `POST /api/print`. En Linux la lista está vacía.

```json
{
  "printers": ["HP LaserJet Pro", "POS-80C", "Microsoft Print to PDF"],
  "count": 3
}
```

### GET /api/discover

Busca servidores Moviu por mDNS en la red local sin autenticación. El parámetro opcional `timeout` fija la espera en segundos, 3 por defecto.

El descubrimiento por mDNS está disponible cuando el alcance es **Red local**, tanto con clave como sin ella. En **Solo este equipo**, Moviu no se anuncia en la LAN, aunque puede buscar otros servidores.

```json
{
  "servers": [
    {
      "name": "Moviu Print Server._moviu-print._tcp.local.",
      "port": 9000,
      "addresses": ["192.168.1.156"],
      "properties": {"version": "1.12.1", "api_version": "1.0", "protocol": "https"}
    }
  ],
  "count": 1
}
```

---

## Modos de impresión

Copia cualquiera de los siguientes cuerpos JSON en `POST /api/print`. Todos usan simulación. Para enviar un trabajo real, verifica el destino y cambia `simulate` a `false`.

### `text` — Texto preformateado

Imprime literalmente espacios, saltos de línea y caracteres como `ñ` o `₲`. Las tabulaciones avanzan hasta la siguiente columna múltiplo de cuatro. Las líneas largas continúan en la línea siguiente. Con 384 puntos caben 32 columnas y con 576 puntos caben 48.

```json
{
  "mode": "text",
  "content": "Mostrador 2\nCafé             ₲ 8.000\nGracias por tu compra",
  "simulate": true
}
```

Usa texto con contenido visible, de hasta 16.384 caracteres. Los comandos ESC/POS corresponden a `raw` o `raw_text`.

### `ticket` — Tique de venta

El cliente calcula y formatea los importes. Moviu organiza las columnas, ajusta los nombres largos y puede añadir un QR al pie.

```json
{
  "mode": "ticket",
  "content": {
    "title": "Café del Centro",
    "items": [
      {"label": "Café", "qty": 2, "amount": "₲ 16.000"},
      {"label": "Chipa", "amount": "₲ 4.000"}
    ],
    "total": "₲ 20.000",
    "qr": "https://dancolgh.github.io/moviu/",
    "footer": "¡Gracias por tu compra!"
  },
  "simulate": true
}
```

| Campo de `content` | Requisito |
|---|---|
| `title` | Texto obligatorio de hasta 120 caracteres |
| `items` | Lista obligatoria de 1 a 100 artículos |
| `items[].label` | Descripción obligatoria de hasta 256 caracteres |
| `items[].qty` | Opcional. Entero positivo de hasta 16 dígitos o texto de una línea de hasta 16 caracteres. Por defecto se imprime `1` |
| `items[].amount` | Importe de la línea ya calculado. Texto obligatorio de una línea de hasta 48 caracteres |
| `total` | Total ya calculado. Texto obligatorio de una línea de hasta 48 caracteres |
| `qr` | Opcional. Texto o enlace con las mismas restricciones que `qr` |
| `footer` | Texto opcional de hasta 512 caracteres |

Usa solo los campos indicados, con texto visible. Los importes y el total deben caber completos en una línea. `qty`, `amount` y `total` tampoco admiten tabulaciones.

### `html` — HTML sencillo

Moviu extrae el texto y los saltos de línea. Para conservar la composición visual de un documento con estilos, envía una imagen o un PDF.

```json
{
  "mode": "html",
  "content": "<h1>Ticket</h1><p>Gracias por tu compra</p>",
  "printer": {"host": "192.168.1.50", "port": 9100},
  "simulate": true
}
```

El ancho para `text` y `html` va de 64 a 2048 puntos. Para `ticket` va de 256 a 2048. Los tres admiten una salida de hasta 12.000 filas y 8 millones de píxeles por trabajo.

### `qr` — Código QR

Usa texto o un enlace de hasta 1024 bytes en UTF-8. Moviu centra el símbolo y deja un margen de cuatro módulos. Si el ancho del papel impide imprimir al menos tres puntos por módulo, la API devuelve `400`. Acorta el contenido o elige un rollo más ancho.

```json
{
  "mode": "qr",
  "content": "https://dancolgh.github.io/moviu/",
  "simulate": true
}
```

### `barcode` — Código de barras lineal

`content` debe incluir exactamente dos cadenas, `type` y `value`. Conserva los ceros iniciales enviando los dígitos entre comillas. El valor admite de 1 a 80 caracteres, con al menos uno distinto de un espacio, y debe caber en el papel con al menos dos puntos por módulo. Los modos `qr` y `barcode` admiten anchos de hasta 4096 puntos.

```json
{
  "mode": "barcode",
  "content": {"type": "ean13", "value": "779123456789"},
  "simulate": true
}
```

| `type` | `value` |
|---|---|
| `ean13` | 12 o 13 dígitos |
| `ean8` | 7 u 8 dígitos |
| `upca` | 11 o 12 dígitos |
| `code128` | Caracteres ASCII imprimibles |
| `code39` | Mayúsculas de A a Z, dígitos, espacios y signos `. $ / + % -` |

Para EAN y UPC-A, Moviu calcula el último dígito si falta y lo comprueba si ya está presente. El ejemplo imprime `7791234567898`. Si el dígito es incorrecto o las barras no caben, devuelve `400`.

### `image` — Imágenes

Admite PNG, JPEG, WebP, AVIF, GIF, TIFF, BMP, JPEG 2000, DIB, ICO, PCX, PPM, QOI, TGA, XBM y XPM, según los códecs instalados. Envía los bytes en base64, hexadecimal o una URI `data:image/...;base64,`. Moviu aplica la orientación EXIF, coloca la transparencia sobre blanco y reduce las imágenes que exceden el ancho del rollo. Las imágenes pequeñas conservan su tamaño. Para archivos animados o multipágina se procesa solo el primer cuadro.

```json
{
  "mode": "image",
  "content": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAGAAAAAwAQAAAADGbUJiAAAAtElEQVR4nM3RMQ6CQBCF4X8WYiwoLC05AifQPYo3kWNYehPBE3AESksKC2KQZ8EESDyATjHZL9lMZt+aWCrwGwzTqYMA44QWkKqzJMmkAFQA8gENwMvR4y3g4zrHG+AKmLjfVILVBwIQr/A2v5Z3MATHvoc+c6QvaHaORFCdAKRa5XFE9bQbsR1tflzRDZsZ2+djO2MztsUMU4xLICXlglOyimqXrpBdVgj5Cha/47V/+OClPgbKPdIFBj3/AAAAAElFTkSuQmCC",
  "simulate": true
}
```

Cada imagen admite hasta 32 MiB decodificados y 32 millones de píxeles de origen. Los mismos límites se aplican a `hybrid`.

### `svg` — Gráficos vectoriales estáticos

Envía XML en UTF-8, base64 o una URI `data:image/svg+xml` en base64 o con codificación porcentual. Indica `viewBox` o un ancho y alto positivos. Si usas porcentajes, incluye también `viewBox`. El dibujo se adapta al ancho del rollo.

```json
{
  "mode": "svg",
  "content": "<svg viewBox='0 0 96 48'><path d='M20 36V12L48 32L76 12V36' fill='none' stroke='black' stroke-width='5'/></svg>",
  "simulate": true
}
```

- Dentro de `svg` se admiten `g`, `path`, `rect`, `line`, `circle`, `ellipse`, `polyline`, `polygon`, `text`, `tspan`, `title` y `desc`. Usa atributos para los estilos.
- Se rechazan `DOCTYPE`, declaraciones de entidades, scripts, eventos, imágenes incrustadas, referencias externas, `use`, hojas de estilo, filtros y degradados.
- El límite es de 1 MiB decodificado, 16.384 elementos y 32 niveles de profundidad. Las dimensiones y los valores absolutos de `viewBox` admiten hasta 10 millones.

### `pdf` — Rollos térmicos, hojas y PDF nativo

Envía el PDF en base64 o como URI `data:application/pdf;base64,`. En todas las rutas se admiten hasta 32 MiB decodificados y se requiere la cabecera `%PDF` dentro de los primeros 1024 bytes.

| Destino | `raw_mode` | Resultado |
|---|---|---|
| `printer.name` explícito | `false` | Renderiza con el controlador de Windows (GDI) |
| `printer.name` explícito | `true` | Envía el archivo original a la cola RAW de Windows |
| TCP explícito o de la configuración | `false` | Convierte cada página al ancho térmico y genera ESC/POS |
| TCP explícito o de la configuración | `true` | Envía el PDF original al destino |
| Puente USB predeterminado sin destino explícito | Cualquier valor | Convierte el PDF a ESC/POS y lo envía a la cola del puente |

Activa `raw_mode` únicamente si la impresora interpreta PDF nativo. Con `simulate: true`, un PDF nativo o con `printer.name` explícito se conserva como `.pdf` en `preview.payload_path`. La simulación omite la conexión y el controlador. Con `printer.name` y `raw_mode: false`, comprueba que el documento se pueda abrir, valida las opciones de papel y devuelve el número de páginas. Solo el equipo de destino puede confirmar si admite esas opciones.

**En una térmica**, el renderizado admite hasta 100 páginas sin contraseña. Cada página respeta su área visible, orientación y proporciones. Moviu une las páginas en orden y realiza un solo corte. La salida térmica de `pdf`, `image`, `hybrid` y `svg` admite hasta 4096 puntos de ancho, 32.768 filas y 16 millones de píxeles en total.

**Con el controlador de Windows**, elige `paper_size` (`A3`, `A4`, `A5`, `A6`, `Letter`, `Carta`, `Legal`, `Oficio`, `Tabloid`, `Ledger`, `Statement`, `Executive`, `B4`, `B5` o código numérico `DMPAPER`) o las dos medidas en milímetros. `orientation` se aplica solo al trabajo actual. Moviu procesa cada página por separado. Admite hasta 1000 páginas sin contraseña y 80 millones de píxeles por página a la resolución seleccionada. Si superas este límite, reduce `dpi`. El controlador determina los tamaños disponibles.

<details>
<summary>Probar un PDF térmico de una página</summary>

```json
{
  "mode": "pdf",
  "content": "JVBERi0xLjcKJcK1wrYKJSBXcml0dGVuIGJ5IE11UERGIDEuMjkuMAoKMSAwIG9iago8PC9UeXBlL0NhdGFsb2cvUGFnZXMgMiAwIFIvSW5mbzw8L1Byb2R1Y2VyKE11UERGIDEuMjkuMCk+Pj4+CmVuZG9iagoKMiAwIG9iago8PC9UeXBlL1BhZ2VzL0NvdW50IDEvS2lkc1s0IDAgUl0+PgplbmRvYmoKCjMgMCBvYmoKPDw+PgplbmRvYmoKCjQgMCBvYmoKPDwvVHlwZS9QYWdlL01lZGlhQm94WzAgMCA5NiA0OF0vUm90YXRlIDAvUmVzb3VyY2VzIDMgMCBSL1BhcmVudCAyIDAgUi9Db250ZW50c1s1IDAgUl0+PgplbmRvYmoKCjUgMCBvYmoKPDwvTGVuZ3RoIDU0L0ZpbHRlci9GbGF0ZURlY29kZT4+CnN0cmVhbQp42uMq5DIyUDA0UsgF0cZmCjlcJhYKhiDa3AzCB9JA+RwuU4VyLgMFEAxyVwjmCuQCAFh3C1UKZW5kc3RyZWFtCmVuZG9iagoKeHJlZgowIDYKMDAwMDAwMDAwMCA2NTUzNSBmIAowMDAwMDAwMDQyIDAwMDAwIG4gCjAwMDAwMDAxMjAgMDAwMDAgbiAKMDAwMDAwMDE3MiAwMDAwMCBuIAowMDAwMDAwMTkzIDAwMDAwIG4gCjAwMDAwMDAyOTggMDAwMDAgbiAKCnRyYWlsZXIKPDwvU2l6ZSA2L1Jvb3QgMSAwIFI+PgpzdGFydHhyZWYKNDIwCiUlRU9GCg==",
  "simulate": true
}
```

</details>

### `raw` — Bytes directos

Envía los bytes del dispositivo en hexadecimal o base64. Si una cadena admite ambas interpretaciones, se interpreta como hexadecimal.

```json
{
  "mode": "raw",
  "content": "1b401b6101486f6c610a1d5630",
  "simulate": true
}
```

### `raw_text` — Texto con comandos

Interpreta los escapes `\n`, `\r` y `\xHH` y codifica el resultado con `code_page`. En JSON duplica la barra invertida de los escapes hexadecimales. Por defecto usa `cp858`. Para las páginas de códigos conocidas, Moviu antepone el comando `ESC t n`. Sustituye con `?` los caracteres que la codificación no admite. Otras opciones habituales son `cp437`, `cp850`, `cp852`, `cp860`, `cp863`, `cp865`, `cp866`, `cp1252` y `latin-1`.

```json
{
  "mode": "raw_text",
  "content": "\\x1b@Pedido 42\nTotal: 20000\n\\x1dV\\x00",
  "code_page": "cp858",
  "simulate": true
}
```

### `hybrid` — Imagen seguida de comandos ESC/POS

Envía la imagen como en `image` y los comandos como en `raw`. Moviu concatena ambos bloques sin insertar un corte. El objeto `content` también puede enviarse como cadena JSON serializada.

```json
{
  "mode": "hybrid",
  "content": {
    "image": "iVBORw0KGgoAAAANSUhEUgAAAGAAAAAwAQAAAADGbUJiAAAAtElEQVR4nM3RMQ6CQBCF4X8WYiwoLC05AifQPYo3kWNYehPBE3AESksKC2KQZ8EESDyATjHZL9lMZt+aWCrwGwzTqYMA44QWkKqzJMmkAFQA8gENwMvR4y3g4zrHG+AKmLjfVILVBwIQr/A2v5Z3MATHvoc+c6QvaHaORFCdAKRa5XFE9bQbsR1tflzRDZsZ2+djO2MztsUMU4xLICXlglOyimqXrpBdVgj5Cha/47V/+OClPgbKPdIFBj3/AAAAAElFTkSuQmCC",
    "commands": "486f6c610a1d5630"
  },
  "simulate": true
}
```

### Etiquetas para impresoras compatibles

Elige el lenguaje que entiende el equipo. Moviu envía comandos a la impresora y no traduce entre lenguajes de etiquetas. La simulación permite revisar el texto y los bytes preparados. El diseño final depende de la impresora.

#### `zpl`

Acepta comandos ZPL en texto o base64, con `latin-1` por defecto. Para una etiqueta completa, encierra el contenido entre `^XA` y `^XZ`. Este modo conserva la interpretación de escapes de texto y hexadecimales.

```json
{
  "mode": "zpl",
  "content": "^XA^FO50,50^ADN,36,20^FDMoviu^FS^XZ",
  "simulate": true
}
```

#### `tspl`

Incluye `CLS` antes de cada bloque de impresión y termina con `PRINT n` o `PRINT n,m`.

```json
{
  "mode": "tspl",
  "content": "SIZE 60 mm,40 mm\nGAP 2 mm,0\nCLS\nTEXT 24,24,\"3\",0,1,1,\"Moviu\"\nPRINT 1",
  "simulate": true
}
```

#### `epl`

Cada etiqueta requiere `N` y termina con `Pn` o `Pn,m`.

```json
{
  "mode": "epl",
  "content": "N\nq480\nQ320,16\nA24,24,0,3,1,1,N,\"Moviu\"\nP1",
  "simulate": true
}
```

#### `cpcl`

Empieza con `! desplazamiento dpiX dpiY alto copias` y termina con `PRINT`. Usa enteros de hasta seis dígitos. Solo el desplazamiento puede ser cero.

```json
{
  "mode": "cpcl",
  "content": "! 0 200 200 320 1\nTEXT 4 0 24 24 Moviu\nFORM\nPRINT",
  "simulate": true
}
```

**Reglas de TSPL, EPL y CPCL**

- Envía texto con saltos reales de línea, escritos como `\n` en JSON. Moviu normaliza los finales de línea a CRLF y conserva las barras invertidas literales. Usa `raw` para comandos binarios como `BITMAP` o `DOWNLOAD` en TSPL, `GW` o `GM` en EPL y `CG` o `C-GRAPHICS` en CPCL.
- Se comprueban el inicio y cierre de cada etiqueta y el número de copias. El equipo interpreta los comandos de dibujo.
- El límite por trabajo es de 1 MiB tras la codificación, 10.000 líneas incluidas las vacías y 1000 etiquetas sumando bloques y copias. Las cantidades deben ser positivas. En TSPL y EPL, `n,m` cuenta como `n × m`.
- `code_page` debe coincidir con la impresora. Se admite `latin-1` por defecto y también `utf-8`, `ascii`, `cp437`, `cp850`, `cp852`, `cp858`, `cp860`, `cp863`, `cp865`, `cp866`, `cp1250`, `cp1251` y `cp1252`. Los caracteres incompatibles producen un error.

---

## Ejemplos prácticos

Estos ejemplos usan `X-API-Key` y la CA local de Moviu. Sustituye la IP, la clave y el destino por los de tu instalación. Si has desactivado la autenticación, consulta [Ejemplos sin API key](#ejemplos-sin-api-key).

### cURL con un trabajo térmico

```bash
curl --cacert "$HOME/.moviu_printer/ca_cert.pem" \
  "https://127.0.0.1:9000/api/print" \
  -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"mode":"html","content":"<p>Prueba</p>","simulate":true}'
```

### Python con un PDF para Windows

Este ejemplo simula un envío a una impresora instalada en Windows. Al imprimir, el controlador recibe una solicitud de papel A5 apaisado. Para papel personalizado, sustituye `"paper_size": "A5"` por `"paper_width_mm": 80, "paper_height_mm": 200`.

```python
from base64 import b64encode
from pathlib import Path
import os
import requests

response = requests.post(
    "https://127.0.0.1:9000/api/print",
    headers={"X-API-Key": os.environ["API_KEY"]},
    json={
        "mode": "pdf",
        "content": b64encode(Path("documento.pdf").read_bytes()).decode("ascii"),
        "printer": {"name": "HP LaserJet Pro"},
        "dpi": 300,
        "paper_size": "A5",
        "orientation": "landscape",
        "simulate": True,
    },
    verify=str(Path.home() / ".moviu_printer" / "ca_cert.pem"),
    timeout=30,
)
response.raise_for_status()
print(response.json()["preview"]["payload_path"])
```

### JavaScript con vista previa

Con la CA instalada en el dispositivo cliente, consulta primero los formatos disponibles y muestra el PNG recibido en la simulación.

```javascript
const base = 'https://192.168.1.100:9000/api';
const headers = { 'X-API-Key': 'YOUR_API_KEY' };
const formats = await fetch(base + '/formats', { headers });
if (!formats.ok) throw new Error('No se pudieron consultar los formatos');
const { modes } = await formats.json();
if (!modes.includes('qr')) throw new Error('Esta versión de Moviu requiere una actualización');

const response = await fetch(base + '/print', {
  method: 'POST',
  headers: { ...headers, 'Content-Type': 'application/json' },
  body: JSON.stringify({
    mode: 'qr',
    content: 'https://dancolgh.github.io/moviu/',
    simulate: true
  })
});
if (!response.ok) throw new Error('HTTP ' + response.status);
const { preview } = await response.json();
const image = new Image();
image.src = 'data:image/png;base64,' + preview.image_base64;
image.alt = 'Vista previa del QR';
document.body.append(image);
```

---

## Ejemplos sin API key

Activa **Permitir impresión sin API key** antes de usar estos ejemplos. Con **Solo este equipo**, ejecútalos desde el equipo de Moviu. Con **Red local**, reemplaza `127.0.0.1` por la IP real de Moviu y ejecútalos desde cualquier dispositivo de esa LAN. Los ejemplos usan `simulate: true` para comprobar la integración. Cambia el valor a `false` para imprimir.

### cURL con la CA local

```bash
curl --cacert "$HOME/.moviu_printer/ca_cert.pem" \
  -X POST "https://127.0.0.1:9000/api/print" \
  -H "Content-Type: application/json" \
  -d '{"mode":"raw_text","content":"Prueba sin API key","simulate":true}'
```

### Python - requests

```python
from pathlib import Path
import requests

response = requests.post(
    "https://127.0.0.1:9000/api/print",
    json={"mode": "raw_text", "content": "Prueba sin API key", "simulate": True},
    verify=str(Path.home() / ".moviu_printer" / "ca_cert.pem"),
    timeout=30,
)
response.raise_for_status()
print(response.json())
```

### JavaScript - fetch desde el navegador local

Instala la CA de Moviu en el equipo o navegador antes de ejecutar la llamada HTTPS.

```javascript
const response = await fetch('https://127.0.0.1:9000/api/print', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    mode: 'raw_text',
    content: 'Prueba sin API key',
    simulate: true
  })
});
if (!response.ok) throw new Error(`HTTP ${response.status}`);
console.log(await response.json());
```

La página web puede estar alojada fuera del equipo de Moviu, pero debe abrirse en su navegador local. Si se abre desde una tablet u otra PC, `127.0.0.1` apunta a ese dispositivo y no al equipo de Moviu.

## Simulación y previsualización

Con `simulate: true`, Moviu prepara el trabajo sin abrir conexiones de impresión ni llamar al controlador del sistema. Si omites `simulate` se respeta `simulate_printer`. El valor explícito `false` tiene prioridad sobre la configuración global.

La respuesta incluye `status: "simulated"` y `preview`. Los archivos se guardan en `~/.moviu_printer/simulated_jobs/` del equipo que ejecuta Moviu. `preview.payload_path` es una ruta local. Para mostrar la vista previa en un navegador remoto usa los datos incluidos en la respuesta.

| Trabajo | Campos de `preview` |
|---|---|
| Todos los trabajos con `simulate: true` | `job_id`, `payload_path`, `payload_sha256` con los 16 primeros caracteres hexadecimales del SHA-256 y el destino |
| `html`, `text`, `ticket`, `svg`, `image`, `qr`, `barcode`, `hybrid` y PDF térmico | `image_base64`, PNG sin el prefijo de URI. Para `hybrid` muestra solo la imagen. `html` incluye también el HTML original |
| PDF con `printer.name` explícito o TCP con `raw_mode: true` | `payload_path` apunta al PDF original. En los demás trabajos apunta a un archivo `.bin` |
| `raw_text` y los cuatro lenguajes de etiquetas | `text` y `encoding` |
| `raw` | `hex` |

---

## Puente TCP → USB

Recibe bytes crudos por TCP y los envía a una impresora USB local.

En **Impresoras → Puente USB**, activa **Habilitar puente TCP a USB**, selecciona la impresora y pulsa **Iniciar**. El puente escucha en `127.0.0.1` con **Solo este equipo** o en `0.0.0.0` con **Red local**. El puerto predeterminado es `9100`. El protocolo TCP crudo no utiliza cabeceras HTTP ni `X-API-Key`.

Para simular un envío al puente desde la API sin clave, indica el host y el puerto TCP locales.

```json
{
  "mode": "raw_text",
  "content": "Prueba por puente USB\n",
  "printer": {"host": "127.0.0.1", "port": 9100},
  "simulate": true
}
```

Envía el JSON con `Content-Type: application/json` a `https://127.0.0.1:9000/api/print` desde el equipo de Moviu, sin `X-API-Key`. Reemplaza los puertos si cambiaste su configuración. Para enviar el trabajo al puente, cambia `simulate` a `false`. El siguiente ejemplo TCP directo **imprime de verdad**, sin pasar por la simulación de la API.

```python
import socket
payload = b"\x1b@Hola\n"  # ESC @ + Texto
with socket.create_connection(("127.0.0.1", 9100), timeout=5) as s:
    s.sendall(payload)
```

---

## Errores comunes

| Código | Causa |
|--------|-------|
| `400` | Trabajo no procesable. Revisa `detail` si el contenido es inválido, el código no cabe, falta un campo del tique, la etiqueta está incompleta o falla la impresora |
| `401` | API key ausente o incorrecta en el modo con clave |
| `403` | Cliente remoto rechazado en el modo local sin clave |
| `422` | Esquema de solicitud inválido. Comprueba el modo, los tipos de datos y los rangos de los campos |
| Sin respuesta HTTP | Comprueba que Moviu esté iniciado, que la URL y el puerto sean correctos y que el modo elegido permita acceso desde el equipo cliente |
| `500` | Error interno (revisar logs en `~/.moviu_printer/app.log`) |

---

## Archivos relevantes

- API en `moviu_server/server.py`
- Procesamiento en `moviu_server/printer.py`
- Texto y tiques en `moviu_server/tickets.py`
- Imágenes, SVG y PDF en `moviu_server/documents.py`
- QR y códigos de barras en `moviu_server/codes.py`
- Etiquetas TSPL, EPL y CPCL en `moviu_server/labels.py`
- Impresión del sistema en `moviu_server/system_printer.py`
- mDNS en `moviu_server/mdns.py`
- Configuración en `moviu_server/config.py`
- Puente TCP → USB en `tcp_usb_bridge/printer_bridge.py`
