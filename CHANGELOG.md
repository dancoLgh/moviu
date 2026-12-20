# Changelog

Todos los cambios notables en este proyecto serán documentados en este archivo.

## [1.12.1] - 2026-12-20

### Simulaciones
- En **Impresoras → Papel y corte**, pulsa **Abrir carpeta** junto a **Simular impresión** para revisar los trabajos guardados. El acceso funciona aunque la simulación esté desactivada.
- **Actividad → Abrir simulaciones** sigue disponible. Si el sistema no puede crear o abrir la carpeta, Moviu muestra su ubicación.

## [1.12.0] - 2026-12-12

### Cola de impresión
- En modo fácil y avanzado, **Inicio** muestra los trabajos pendientes y los errores de Windows o de CUPS en Linux. Pulsa **Revisar cola** para ver los documentos y la impresora afectada.
- Puedes quitar solo los trabajos con error, vaciar una cola o todas y reiniciar el servicio de impresión. Si la impresión se traba, **Limpiar y reiniciar** reúne los dos pasos.
- Moviu pide confirmación y conserva los trabajos que llegan después. El reinicio afecta a todas las impresoras del equipo y puede requerir permisos de administrador.
- El monitor es local. Los envíos directos por TCP y las simulaciones quedan fuera de la cola del sistema.

## [1.11.0] - 2026-12-12

### Nuevos formatos
- Imprime un ticket desde JSON con productos, cantidades, importes y QR opcional. El modo de texto conserva los espacios y las columnas. Ambos admiten ñ, tildes y el símbolo ₲.
- Genera QR, Code 128, Code 39, EAN-13, EAN-8 y UPC-A sin servicios externos. Moviu verifica el dígito de control de los códigos comerciales y avisa si el código no cabe en el papel.
- Imprime gráficos SVG estáticos y envía etiquetas TSPL/TSPL2, EPL2 y CPCL a equipos compatibles. Se mantiene ZPL.
- Consulta los 15 modos, los tipos de código de barras y el ancho en puntos con `GET /api/formats`. La [guía de integración](https://github.com/dancoLgh/moviu/blob/main/docs/API_INTEGRACION.md) incluye ejemplos en simulación.

### Impresión y simulación
- Cada página de un PDF térmico se ajusta al ancho del rollo. Las imágenes respetan su orientación y la transparencia se imprime sobre fondo blanco.
- Se corrigió un fallo que podía enviar PDF a una impresora de Windows o por TCP en modo nativo aun con la simulación activada. Ahora puedes revisar el archivo sin imprimir.
- En Windows, los PDF se procesan página por página. Si la cola RAW acepta solo parte del archivo, Moviu continúa desde el último byte recibido.
- La prueba de arranque comprueba las fuentes y los módulos de impresión antes de instalar una actualización automática.

## [1.10.0] - 2026-12-12

### Actualizaciones
- Al abrir Moviu en Windows o Linux, la aplicación busca una versión estable más reciente y la instala automáticamente antes de iniciar los servicios de impresión.
- La búsqueda usa las versiones públicas de GitHub y tiene una segunda vía en la web de Moviu. Se eliminó el campo del token de GitHub y se retira la credencial guardada al cargar los ajustes.
- Si la consulta o la descarga fallan, Moviu sigue funcionando con la versión instalada. Puedes volver a intentarlo desde **Configuración → Actualizaciones**.
- La instalación verifica el archivo con SHA-256 y prueba el arranque. Si la nueva versión no inicia, Moviu restaura la anterior sin repetir la instalación en ese reinicio.

Si el buscador de una versión anterior falla, sal de Moviu desde la bandeja del sistema y reemplaza el ejecutable una vez con la [descarga para Windows](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Windows-x86_64.exe) o [para Linux](https://github.com/dancoLgh/moviu/releases/latest/download/MoviuPrintServer-Linux-x86_64). Se conservan las preferencias y las impresoras.

## [1.9.0] - 2026-12-12

### Apariencia
- La aplicación y la web siguen el tema del sistema al abrirse y mientras están en uso. Puedes elegir **Sistema**, **Claro** u **Oscuro** desde la barra superior.
- El modo fácil y el avanzado comparten la misma preferencia. También puedes cambiarla en **Configuración → Apariencia**. Se guarda al instante sin reiniciar el servidor ni aplicar otros ajustes pendientes.
- La web recuerda la elección en el navegador, la sincroniza entre pestañas y muestra la captura de Moviu en el tema elegido.
- El portal de certificados adapta sus colores al sistema del dispositivo que lo abre.

## [1.8.0] - 2026-12-12

### Aplicación de escritorio
- Inicio reúne el estado del servidor, la impresora, la dirección HTTPS y la actividad reciente. El modo fácil permite controlar el servidor y copiar los datos de conexión.
- Los ajustes se agrupan en Impresoras, Conexión y Configuración. Las preferencias guardadas se conservan al actualizar.
- Actividad muestra el registro completo. Inicio y el modo fácil resumen los últimos trabajos.
- El asistente de configuración y el portal de certificados tienen instrucciones más breves. En pantallas pequeñas se puede desplazar la vista para acceder a todos los controles.

### Web y documentación
- Nueva portada con una vista de la aplicación, descargas para Windows y Linux y un ejemplo de impresión en JavaScript.
- Guías de instalación, integración y uso en red actualizadas con las nuevas rutas de los ajustes.

## [1.7.0] - 2026-11-16

### Añadido
- Asistente inicial con plantillas de configuración para Odoo y ChePos y catálogo ampliable por la comunidad.
- Activación automática del puente USB y del servidor, con selección de impresora y modo de acceso.
- Modo fácil con estado del servidor, botón grande para iniciar o detener, IP copiable sola o con puerto y actividad reciente. Un botón abre la interfaz avanzada completa.
- Vista inicial configurable por plantilla y desde Configuración. Las instalaciones anteriores conservan el modo avanzado.
- Opción de impresión sin API key tanto desde este equipo como desde la red local, con una advertencia que recomienda redes privadas, controladas y seguras.

### Mejorado
- La API key y el alcance de conexión se eligen de forma independiente. La API HTTPS, el portal de certificados, el puente USB y mDNS respetan el alcance seleccionado.
- Odoo ofrece uso local, compartido con clave o compartido sin clave. ChePos comienza en este equipo sin clave.
- El inicio del servidor al abrir Moviu es independiente del inicio de la aplicación con Windows.
- Guardado atómico de la configuración y recuperación al fallar el inicio del puente USB.
- Documentación, guía de red local y página de descarga actualizadas.

## [1.6.0] - 2026-10-05

### Añadido
- Orientación vertical (`portrait`) u horizontal (`landscape`) por trabajo en la API de impresión PDF para impresoras del sistema en Windows.
- Compatibilidad de la orientación con tamaños estándar, incluido A5, y medidas personalizadas en milímetros.

### Mejorado
- La orientación se aplica únicamente al trabajo enviado, sin modificar la configuración global de la impresora. Si se omite, se conserva la orientación del controlador.
- La API valida la orientación solicitada y devuelve la orientación aplicada en la respuesta.
- Documentación de integración y página de descargas actualizadas para la nueva versión.

### Integración con Odoo
- El módulo `direct_print_backoffice_moviu` de Odoo 19, versión `19.0.1.0.3`, permite seleccionar A5 y orientación, y corrige el botón «Imprimir Directo» para respetar el reporte asignado, como KuDE.
- Es necesario actualizar también el módulo de Odoo para disponer de esos controles. El tamaño y la orientación ajustan el PDF a la hoja; no rediseñan la plantilla del reporte.

## [1.5.0] - 2026-10-04

### Añadido
- Opción «Permitir impresión sin API key» en Conexión, limitada al equipo donde está instalado Moviu.
- Impresión, consulta de estado y listado de impresoras sin cabecera `X-API-Key` cuando está activo el modo local.

### Mejorado
- Al activar la impresión sin clave, la API HTTPS, el portal de certificados y el puente USB escuchan únicamente en `127.0.0.1`; se deshabilitan los controles de acceso por LAN y el anuncio mDNS.
- Los servicios activos se reinician automáticamente al cambiar el modo de acceso. Al desactivarlo, se vuelve a exigir la API key existente.
- La API verifica que las conexiones sin clave procedan de loopback e ignora las cabeceras de proxy para identificar al cliente.

### Corregido
- La configuración de `127.0.0.1` se conserva al reiniciar Moviu, sin convertirla automáticamente en acceso por LAN.
- El puente USB descarta trabajos pendientes de conexiones anteriores después de detenerse.

## [1.4.3] - 2026-09-03

### Añadido
- Pantalla de progreso para mostrar la descarga, verificación SHA-256, prueba de arranque y preparación de la instalación.
- Prueba segura del ejecutable descargado antes de cerrar o reemplazar la versión instalada.

### Mejorado
- Los binarios empaquetados deben superar una prueba de carga de SSL y de las dependencias de la aplicación antes de publicarse en GitHub Releases.

## [1.4.2] - 2026-09-02

### Corregido
- El reinicio posterior a una actualización usa un entorno nuevo de PyInstaller y ya no intenta cargar archivos desde un directorio temporal `_MEI` eliminado.
- El arranque de recuperación también limpia el entorno de PyInstaller para que la versión anterior pueda abrirse correctamente después de un rollback.

### Importante
- La actualización desde `v1.4.0` o `v1.4.1` debe instalarse manualmente una sola vez debido al error de reinicio de esas versiones. Las actualizaciones automáticas posteriores funcionarán desde `v1.4.2`.

## [1.4.1] - 2026-09-02

### Corregido
- La ventana de novedades ahora muestra el historial completo incluido con la aplicación en lugar de las notas genéricas de GitHub.
- Si el historial incluido no está disponible o no puede leerse, la aplicación abre la página de releases como alternativa.

### Mejorado
- Los GitHub Releases usan el `CHANGELOG.md` completo como notas, tanto al crearlos como al reprocesarlos.

## [1.4.0] - 2026-09-02

### Añadido
- Actualización automática y verificada del ejecutable desde la propia aplicación en Windows y Linux.
- Archivo `SHA256SUMS.txt` en cada release para verificar la integridad de los binarios descargados.
- Restauración automática de la versión anterior si la aplicación actualizada no confirma su arranque.

### Mejorado
- Las configuraciones de conexión, aplicación y puente USB tienen secciones y acciones de guardado claramente agrupadas.
- La búsqueda y descarga de actualizaciones se ejecuta en segundo plano para no bloquear la interfaz.

## [1.3.0] - 2026-08-27

### Añadido
- Margen configurable de 0 a 20 líneas antes del corte ESC/POS para evitar cortar el contenido demasiado al ras.
- Opción `cut_margin_lines` en la API para ajustar el margen de corte por trabajo.

### Mejorado
- La configuración de la aplicación se valida por completo antes de modificar o guardar los valores activos.

## [1.2.0] - 2026-08-09

### Añadido
- Ayuda contextual mediante botones `?` en los principales campos técnicos de la aplicación.
- Página de ayuda integrada para configurar impresoras de red, el puente USB, la API y los certificados.
- URL visible y copiable del portal HTTP para instalar el certificado CA en los clientes.

### Mejorado
- Las configuraciones nuevas usan `127.0.0.1` como destino de impresión predeterminado para facilitar el uso del puente USB local.
- El panel de inicio identifica si el destino apunta al puente USB local o a una impresora de red.
- El aviso de actualización dirige a la sección de descargas del sitio de Moviu.
- El sitio del proyecto incorpora iconografía consistente, una historia de integración con Odoo y el flujo opcional de aportes mediante dLocal Go.

## [1.1.0] - 2026-08-07

### Añadido
- Portal local para instalar la CA de Moviu, con descarga segura, instrucciones por plataforma y huella SHA-256 verificable.
- Configuración guiada del firewall para permitir solo las conexiones necesarias desde la red local en Windows, UFW y firewalld.
- GitHub Pages con presentación del producto, descargas y documentación para usuarios y desarrolladores.
- Compilación automatizada de ejecutables de Windows y Linux desde el tag de cada release.

### Mejorado
- Rediseño completo de la aplicación de escritorio con dashboard, navegación lateral, panel avanzado y vista de actividad.
- Nuevo icono de marca para la ventana, la bandeja del sistema y los ejecutables empaquetados.
- Inicio del servidor más confiable, con publicación mDNS únicamente después de confirmar que HTTPS está disponible.
- Manejo seguro de eventos de interfaz, logs, actualizaciones y puente USB desde procesos en segundo plano.
- Los cambios de configuración reinician el servicio activo para aplicarse inmediatamente y mantener correcta la URL mostrada.

### Corregido
- Los errores de inicio y ejecución de Uvicorn ahora llegan al registro de actividad de la aplicación.
- Las reglas de firewall administradas por Moviu pueden retirarse; las reglas de apertura solo se crean cuando UFW está activo.

## [1.0.5] - 2026-07-09

### Corregido
- Se silencia el traceback benigno `WinError 10054` que Windows puede registrar al cerrar conexiones HTTPS ya terminadas por el cliente.

## [1.0.4] - 2026-07-09

### Corregido
- Mejora de estabilidad para impresión PDF con tamaños de hoja personalizados en Windows.

## [1.0.3] - 2026-06-29

### Corregido
- El puente TCP -> USB ahora valida que la impresora seleccionada exista antes de iniciar.
- Si la impresora USB desaparece mientras el puente está activo, el estado y los logs muestran un error explícito.
- Los errores al enviar RAW a una impresora local ahora se devuelven como errores controlados en vez de `500` genérico.

## [1.0.2] - 2026-01-25

### Añadido
- **Soporte para Repositorios Privados**: Opción para configurar un GitHub Token y permitir actualizaciones desde repositorios privados.
- **Formateo Markdown en Novedades**: Las notas de versión ahora se muestran con formato enriquecido (títulos, negritas, listas).
- **Instancia Única**: El programa ahora detecta si ya se está ejecutando y trae la ventana existente al primer plano en lugar de abrir una nueva.

### Mejorado
- **Interfaz Avanzada**: Nuevo campo para el GitHub Token en la pestaña de configuración avanzada.
- **Diálogo de Novedades**: Mejora en el tamaño y espaciado de la ventana de visualización de cambios.

## [1.0.1] - 2026-01-25

### Añadido
- **Sistema de Actualizaciones**: Integración con GitHub Releases para notificaciones automáticas de nuevas versiones.
- **Botón "Copiar API Key"**: Acceso rápido a las credenciales desde la pestaña de Información.
- **Botón "Buscar Actualizaciones"**: Comprobación manual de nuevas versiones.

### Mejorado
- **Interfaz de Usuario (UX)**: Rediseño completo con Dashboard de estado y organización por pestañas (Información, Configuración, Puente USB, Avanzado, Logs).
- **Indicadores de Estado**: Nuevos indicadores visuales grandes (Verde/Rojo) para saber instantáneamente si el servidor está corriendo.
- **Soporte de Transparencia**: Ahora las imágenes con fondo transparente se imprimen correctamente sobre fondo blanco, evitando bloques negros.
- **Impresión Inteligente (Chunking)**: Las imágenes grandes ahora se dividen en partes de 128px para evitar que las impresoras se cuelguen o impriman basura por saturación de memoria.
- **Robustez Híbrida**: Soporte mejorado para imágenes en formato hexadecimal en el modo `hybrid`.

---

## [1.0.0] - 2026-01-20

### Añadido
- Versión inicial de Moviu Print Server.
- Soporte para modos: HTML, Imagen, PDF, RAW, RAW_TEXT, ZPL y Hybrid.
- Descubrimiento de servicios vía mDNS (Bonjour).
- Puente TCP -> USB para impresoras locales en Windows.
- Servidor HTTPS con certificados autogenerados.
- Modo de simulación para desarrollo.
