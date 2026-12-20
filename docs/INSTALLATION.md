# Instalacion y distribucion

Esta guia cubre la instalacion de Moviu Print Server, la ejecucion desde codigo fuente y la generacion de binarios.

## Binarios publicados

Descarga la version mas reciente desde GitHub Releases:

- [Windows x86-64](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Windows-x86_64.exe)
- [Linux x86-64](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Linux-x86_64)
- [Historial de versiones](https://github.com/dancoLgh/moviu/releases)

## Actualizaciones automáticas

Desde la versión 1.10.0, cada vez que abres Moviu se comprueba si hay una versión estable más reciente. La búsqueda y la descarga son públicas. Si hay una actualización, Moviu la descarga, comprueba su integridad con SHA-256 y prueba el arranque antes de reemplazar el ejecutable. La aplicación vuelve a abrirse y retoma el inicio configurado del servidor y el puente USB.

Si no hay conexión o falla la descarga, Moviu abre la versión instalada. Para volver a intentarlo, en el modo avanzado elige **Configuración → Actualizaciones → Buscar actualizaciones**. Si la nueva versión no consigue iniciar, se recupera el ejecutable anterior.

Si la descarga tarda más de diez segundos y necesitas imprimir, puedes elegir **Abrir sin actualizar**. Moviu volverá a buscar la actualización en el próximo inicio.

Para actualizar automáticamente, usa el ejecutable de Windows o Linux x86-64 en una carpeta donde puedas escribir. Al ejecutar el código fuente o usar una carpeta protegida, el botón de búsqueda ofrece abrir la descarga manual.

### Si falla el buscador de una versión anterior

Este procedimiento también sirve para las versiones 1.4.0 y 1.4.1, que no pueden completar el reinicio automático.

1. Descarga el archivo de Windows o Linux desde los enlaces de arriba.
2. Espera a que terminen las impresiones y selecciona **Salir** en el icono de Moviu de la bandeja del sistema.
3. Reemplaza el ejecutable en su carpeta, conserva el nombre del archivo y vuelve a abrirlo. En Linux, dale permiso de ejecución con `chmod +x`.

Solo hace falta hacerlo una vez. Se conservan las impresoras, la clave de la API de impresión y las preferencias.

No es obligatorio utilizar un instalador para el modo portátil. Para instalar en una carpeta protegida como `Program Files` sí es necesario un instalador o actualizador firmado que pueda solicitar permisos de administrador; también permite crear accesos directos y ofrecer un desinstalador.

### Windows

1. Descarga `MoviuPrintServer-Windows-x86_64.exe`.
2. Ejecuta la aplicacion. Windows puede solicitar confirmacion la primera vez porque el binario no esta firmado comercialmente.
3. Configura la impresora y elige el modo de acceso descrito en **Primer inicio**.
4. Instala la CA en los equipos que usarán la API HTTPS. Si el servidor está detenido, pulsa **Iniciar servidor**.

### Linux

1. Descarga `MoviuPrintServer-Linux-x86_64`.
2. Dale permiso de ejecucion:

   ```bash
   chmod +x MoviuPrintServer-Linux-x86_64
   ```

3. Inicia la aplicacion:

   ```bash
   ./MoviuPrintServer-Linux-x86_64
   ```

La interfaz requiere un entorno grafico. Algunas funciones de impresoras locales y del puente USB dependen de Windows; la impresion de red y el modo de simulacion pueden utilizarse en Linux.

## Ejecutar desde codigo fuente

Requiere Python 3.10 o posterior.

```bash
git clone https://github.com/dancoLgh/moviu.git
cd moviu
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

En PowerShell, activa el entorno con:

```powershell
.venv\Scripts\Activate.ps1
python main.py
```

La configuracion, certificados y simulaciones se guardan en `~/.moviu_printer/`.

## Primer inicio

En el primer inicio, el asistente ofrece plantillas para impresoras USB en Windows y [configuración manual](#configuración-manual) para impresoras de red o Linux.

### Plantillas para Windows

1. Elige la plantilla **Odoo** o **ChePos**.
2. Selecciona la impresora instalada en Windows para el puente USB. Si no aparece, instálala y pulsa **Actualizar impresoras**.
3. Con Odoo, elige **Solo en este equipo** (predeterminado, sin clave), **Red local con API key** o **Red local sin API key**. ChePos usa siempre este equipo sin clave y omite este paso.
4. Revisa el resumen y pulsa **Finalizar**. El puente USB y el servidor se activan y vuelven a iniciarse al abrir Moviu. Al compartir en red, Windows puede solicitar permisos para configurar el firewall. Si falla, Moviu indica cómo reintentarlo.
5. Instala la CA local en el equipo o los dispositivos que consumirán la API HTTPS.

Si sales antes de finalizar, el asistente vuelve a aparecer en el próximo inicio. Actualizar Moviu conserva tus ajustes. Para repetir el asistente, entra en **Modo avanzado → Configuración → Plantillas** y pulsa **Usar plantilla de configuración**.

### Configuración manual

Elige **Configuración manual** en el asistente para abrir **Impresoras**.

1. En **Impresoras → Destino**, indica la IP y el puerto de la impresora.
2. En **Papel y corte**, ajusta el ancho. Si quieres probar sin gastar papel, activa **Simular impresión**. Pulsa **Guardar cambios**.
3. En **Conexión → Red**, elige el alcance y el puerto de la API (por defecto `9000`). Revisa **API key** según la tabla y guarda los cambios.
4. En **Conexión → Certificados**, genera los certificados e instala la CA local en cada cliente.
5. Pulsa **Iniciar servidor** en **Inicio**. Copia la URL HTTPS y, si corresponde, la API key desde **Conexión**.

| Modo de acceso | Configuración en Conexión | Dirección para el cliente | API key |
|---|---|---|---|
| Desde el mismo equipo, sin clave | Elige **Solo este equipo** y activa **Permitir impresión sin API key** | `https://127.0.0.1:9000` | Se omite |
| Desde el mismo equipo, con clave | Elige **Solo este equipo** y desactiva la opción sin clave | `https://127.0.0.1:9000` | Obligatoria |
| Desde otros dispositivos de la LAN, con clave | Elige **Red local** y desactiva la opción sin clave | `https://<IP-del-equipo-Moviu>:9000` | Obligatoria |
| Desde otros dispositivos de la LAN, sin clave | Elige **Red local** y activa la opción sin clave | `https://<IP-del-equipo-Moviu>:9000` | Se omite |

Los ejemplos usan el puerto predeterminado; reemplaza `9000` si configuraste otro. `0.0.0.0` es la dirección de escucha del servidor: los clientes de la LAN utilizan la IP real del equipo.

### Imprimir sin API key desde este equipo

Disponible desde **v1.5.0**.

1. En **Conexión → Red**, elige **Solo este equipo** para usar `127.0.0.1`. La API, el portal de certificados y el puente USB solo aceptarán conexiones locales y Moviu no se anunciará por mDNS.
2. En **API key**, activa **Permitir impresión sin API key**. El cambio se guarda inmediatamente, conserva el alcance y reinicia el servidor si está activo.
3. Abre `http://127.0.0.1:9001/certificado` desde ese equipo e instala la CA siguiendo las instrucciones. HTTPS sigue siendo necesario aunque no se use clave.
4. Envía los trabajos a `https://127.0.0.1:9000/api/print` sin el header `X-API-Key`.

El programa o navegador que envía el trabajo debe ejecutarse en el equipo de Moviu. Una página web alojada en otro servidor puede imprimir si el navegador que la abre está en ese equipo. Una tablet o una PC distinta no puede enviarle trabajos en este modo. La impresora de destino puede seguir siendo USB o de red.

### Usar el puente USB sin API key

El modo sin clave permite utilizar el puente USB integrado. Para una impresora USB en Windows:

1. En **Impresoras → Puente USB**, activa **Habilitar puente TCP a USB** y selecciona la impresora instalada.
2. Conserva el puerto `9100` o elige otro disponible. Pulsa **Guardar cambios** y luego **Iniciar** en **Puente USB**.
3. El puente sigue el alcance seleccionado en **Conexión**: `127.0.0.1:<puerto-del-puente>` en **Solo este equipo**, o `0.0.0.0:<puerto-del-puente>` en **Red local**.
4. Envía trabajos a la API HTTPS sin `X-API-Key`. Si deseas dirigirlos explícitamente al puerto del puente, utiliza `"printer": {"host": "127.0.0.1", "port": 9100}` en el JSON, cambiando el puerto si corresponde.

También puedes enviar bytes directamente al puerto TCP del puente desde un programa local; ese protocolo no utiliza API key. La API sigue en el puerto `9000` y el puente en `9100`: son servicios distintos.

```powershell
$payload = @{
    mode = "raw_text"
    content = "Prueba por puente USB`n"
    printer = @{ host = "127.0.0.1"; port = 9100 }
} | ConvertTo-Json

Invoke-RestMethod -Uri "https://127.0.0.1:9000/api/print" `
    -Method Post -ContentType "application/json" -Body $payload
```

### Comprobar la conexión sin imprimir

Esta prueba solicita una simulación desde la terminal.

```bash
curl --cacert "$HOME/.moviu_printer/ca_cert.pem" \
  -X POST "https://127.0.0.1:9000/api/print" \
  -H "Content-Type: application/json" \
  -d '{"mode":"raw_text","content":"Prueba local sin clave","simulate":true}'
```

Consulta también los [ejemplos de integración sin API key](API_INTEGRACION.md#ejemplos-sin-api-key).

### Volver a recibir trabajos desde la LAN

Para configurar dos equipos desde el inicio, consulta [Imprimir desde otro equipo de la misma red](RED_LOCAL.md), disponible también como [guía ilustrada en PDF](Moviu_Impresion_en_Red_Local.pdf).

1. Elige si usarás API key. Puedes desactivar **Permitir impresión sin API key** para exigir la clave existente o mantenerla activa para una red privada, controlada y segura.
2. En **Conexión → Red**, selecciona **Red local** y guarda los cambios. Cambiar el alcance conserva tu elección de API key.
3. Si hace falta, pulsa **Habilitar acceso en la red local** en **Conexión → Firewall**.
4. Instala la CA en cada dispositivo cliente desde `http://<IP-del-equipo-Moviu>:9001/certificado` y utiliza la URL HTTPS; envía `X-API-Key` solo si elegiste el modo con clave.

## Carpeta de simulaciones

En **Modo avanzado → Impresoras → Papel y corte**, pulsa **Abrir carpeta** junto a **Simular impresión**. También puedes usar **Actividad → Abrir simulaciones**. Ambos accesos funcionan aunque la simulación esté desactivada y crean la carpeta si todavía no existe.

Los archivos están en el equipo que ejecuta Moviu, dentro del perfil del usuario que inició la aplicación.

- En Windows, pulsa **Win + R**, pega `%USERPROFILE%\.moviu_printer\simulated_jobs` y pulsa **Enter**.
- En Linux, abre `~/.moviu_printer/simulated_jobs` en el gestor de archivos.

## Modo fácil

Las plantillas abren el **Modo fácil**. Desde allí puedes iniciar o detener el servidor, copiar la IP con o sin puerto y consultar la actividad reciente. Para guardar otra vista inicial, pulsa **Modo avanzado**, elige una opción en **Configuración → Inicio → Al abrir Moviu** y pulsa **Guardar cambios**. Las instalaciones anteriores conservan el modo avanzado al actualizar.

## Cola de impresión

En **Modo fácil** o en **Inicio** del modo avanzado, abre **Ver cola**. Si hay un problema, el botón cambia a **Revisar cola**. Moviu actualiza la lista mientras la tienes abierta. Puedes elegir una impresora o **Todas las impresoras**.

1. Si falta papel, la impresora está desconectada o está en pausa, resuelve primero ese problema. Es posible que los documentos se impriman al hacerlo.
2. Si ves un trabajo **Con error**, usa **Eliminar con error** para conservar los demás. **Vaciar cola** también cancela los documentos en espera o en impresión.
3. Si la cola sigue bloqueada, **Limpiar y reiniciar** cancela los trabajos de la selección y reinicia el servicio del equipo. Usa **Reiniciar servicio** para reiniciarlo sin solicitar cancelaciones.

Revisa la cantidad y la impresora antes de confirmar. La cancelación puede afectar a otras personas y no se puede deshacer. Los trabajos que llegan después se conservan. El reinicio afecta a todas las impresoras locales, incluso si eliges una sola. El sistema puede pedir permiso de administrador. Espera a que se actualice la lista antes de reenviar un documento.

El monitor consulta el servicio de impresión de Windows o el servidor CUPS local de Linux. En Linux necesitas CUPS y `libcups.so.2` para ver las colas. El reinicio depende del gestor de servicios y de los permisos del equipo. Las simulaciones y los envíos por TCP directo no usan la cola del sistema. El monitor solo se controla desde la aplicación de escritorio.

## Apariencia

El selector de la barra superior está disponible en ambos modos. También puedes usar **Modo avanzado → Configuración → Apariencia**.

- **Sistema** sigue el tema del equipo y se actualiza en unos segundos cuando cambia. Es la opción inicial, también al actualizar desde una versión anterior. Si el equipo no informa una preferencia, Moviu usa el tema claro.
- **Claro** y **Oscuro** mantienen el tema elegido hasta que selecciones otra opción.

La elección se guarda de inmediato. Puedes cambiarla mientras el servidor imprime y conservar los ajustes que estés editando.

## Generar ejecutables

El archivo `MoviuPrintServer.spec` incluye los recursos visuales de la aplicacion.

```bash
pip install pyinstaller
pyinstaller --noconfirm MoviuPrintServer.spec
```

PyInstaller genera un ejecutable para el sistema operativo donde se realiza la compilacion:

- Windows: `dist/MoviuPrintServer.exe`
- Linux: `dist/MoviuPrintServer`

No es posible generar de forma nativa el ejecutable de Windows desde Linux ni el de Linux desde Windows. Al subir una etiqueta `v*`, el workflow `release-binaries.yml` ejecuta las pruebas, compila ambos sistemas y crea automaticamente la release con sus binarios. La etiqueta debe coincidir con `VERSION` en `moviu_server/config.py`.

## Paquete Debian/Ubuntu

Despues de compilar el binario en Linux:

```bash
mkdir -p dist/deb/DEBIAN dist/deb/usr/local/bin
cp dist/MoviuPrintServer dist/deb/usr/local/bin/moviu-print-server
cat > dist/deb/DEBIAN/control <<'EOF'
Package: moviu-print-server
Version: 1.5.0
Section: utils
Priority: optional
Architecture: amd64
Maintainer: moviu
Description: Servidor local de impresion con API HTTPS
EOF
dpkg-deb --build dist/deb dist/moviu-print-server.deb
sudo dpkg -i dist/moviu-print-server.deb
```

## Seguridad local

- Por defecto, la API exige `X-API-Key`, excepto el endpoint público de descubrimiento.
- **Permitir impresión sin API key** funciona tanto en **Solo este equipo** como en **Red local**. Al activarlo se muestra una advertencia: se recomienda solo en redes privadas, controladas y seguras. El portal HTTP y el puente USB respetan el alcance seleccionado.
- El portal HTTP de instalacion y la descarga de la CA son publicos; solo entregan el certificado publico y nunca la clave privada.
- La clave se guarda en `~/.moviu_printer/config.json` y puede regenerarse desde la interfaz.
- Moviu crea una CA local y certificados HTTPS en `~/.moviu_printer/`.
- Instala el certificado CA exportado solo en dispositivos de confianza de tu red.
- No expongas el servidor directamente a Internet.
