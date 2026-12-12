# Plantillas de configuración

El asistente aparece en el primer inicio. Para repetirlo, entra en **Modo avanzado → Configuración → Plantillas** y pulsa **Usar plantilla de configuración**.

| Plantilla | Opción de acceso | Host API | API key |
|---|---|---|---|
| Odoo | Solo en este equipo (predeterminado) | `127.0.0.1` | Desactivada |
| Odoo | Red local con API key | `0.0.0.0` | Obligatoria |
| Odoo | Red local sin API key | `0.0.0.0` | Desactivada |
| ChePos | Solo en este equipo (automático) | `127.0.0.1` | Desactivada |

Todas las plantillas activan el puente USB incluido, usan la impresora seleccionada y dirigen la impresión al puente local. Desactivan la simulación e inician el puente y el servidor al finalizar y cada vez que se abre Moviu. Para abrir la aplicación al iniciar sesión, marca **Ejecutar Moviu al iniciar sesión** en **Configuración → Inicio**.

El modo compartido de Odoo habilita los puertos configurados de HTTPS, del portal de certificados y del puente USB en el firewall para la red local. Los clientes HTTPS usan la IP real del equipo, no `0.0.0.0`, y envían la API key que aparece en **Conexión** solo si el modo elegido la requiere. Sin clave, se muestra una advertencia y se recomienda usar únicamente redes privadas, controladas y seguras. El protocolo TCP directo del puente no utiliza API key. En todos los modos, los clientes HTTPS deben confiar en la CA de Moviu.

Antes de finalizar se puede retroceder o salir sin aplicar la plantilla. Si la impresora desaparece o el puente no puede iniciarse, el asistente permanece abierto para reintentar. Las configuraciones anteriores al asistente se conservan y no provocan su apertura automática. **Configuración manual** permite continuar con impresoras de red y Linux.

## Vista inicial

Odoo y ChePos abren el **Modo fácil**. Pulsa **Modo avanzado** para ver todos los ajustes. Cada plantilla define `default_interface_mode`. Para cambiar esa preferencia, elige una vista en **Configuración → Inicio → Al abrir Moviu** y pulsa **Guardar cambios**. Cambiar de vista durante el uso conserva la preferencia.

## Añadir una plantilla

El catálogo está en [`moviu_server/configuration_templates.py`](../moviu_server/configuration_templates.py). Añade una entrada a `CONFIGURATION_TEMPLATES`, con un identificador único y estable:

```python
ConfigurationTemplate(
    id="mi-pos",
    label="Mi POS",
    description="Impresión USB desde este equipo.",
    access_modes=(LOCAL_ACCESS,),
    default_interface_mode="simple",  # "advanced" abre la interfaz completa
),
```

Para ofrecer uso compartido con o sin clave, utiliza `access_modes=(LOCAL_ACCESS, SHARED_ACCESS, SHARED_WITHOUT_KEY_ACCESS)`. El primer modo es el predeterminado. El asistente obtiene las opciones del catálogo y solo muestra la pregunta de acceso si la plantilla ofrece varios modos; no hace falta añadir condiciones por nombre a la interfaz. Las plantillas de este catálogo utilizan impresoras instaladas mediante el puente USB.

Incluye pruebas en `tests/test_configuration_templates.py` para cualquier comportamiento nuevo. Ejecuta `PYSTRAY_BACKEND=dummy python -m unittest discover -s tests -v`; las pruebas gráficas de `tests/test_setup_wizard.py` requieren una pantalla o Xvfb en Linux.
