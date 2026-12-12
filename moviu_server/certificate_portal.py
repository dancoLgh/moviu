"""Responsive public page for installing the Moviu local CA certificate."""

from __future__ import annotations

from html import escape


def render_certificate_portal(
    server_url: str,
    download_url: str,
    fingerprint: str | None,
) -> str:
    """Render the certificate download and installation guide."""

    safe_server_url = escape(server_url)
    safe_download_url = escape(download_url, quote=True)
    safe_fingerprint = escape(fingerprint or "Certificado no disponible")
    download_action = (
        f'<a class="primary-button" href="{safe_download_url}" download>'
        '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>Descargar certificado CA</a>'
        if fingerprint
        else '<span class="primary-button disabled">Certificado no disponible</span>'
    )

    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="#f5f8fc">
  <meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0c1321">
  <title>Instalar certificado | Moviu</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #101c34;
      --body: #495b75;
      --blue: #0965f5;
      --link: #055ad6;
      --line: #dfe7f1;
      --tint: #f5f8fc;
      --surface: #fff;
      --step: #eaf2ff;
      --warning: #764309;
      --warning-bg: #fff6e3;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        color-scheme: dark;
        --ink: #f1f6ff;
        --body: #c0cfe4;
        --link: #80baff;
        --line: #293951;
        --tint: #0c1321;
        --surface: #151f30;
        --step: #1c3558;
        --warning: #ffda99;
        --warning-bg: #392e20;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--body);
      background: var(--tint);
      font: 1rem/1.5 system-ui, "Segoe UI", sans-serif;
      overflow-wrap: anywhere;
    }}
    h1, h2, p, ol {{ margin: 0; }}
    h1, h2, strong {{ color: var(--ink); }}
    h1 {{ font-size: clamp(1.65rem, 4vw, 2rem); line-height: 1.2; letter-spacing: -.04em; }}
    h2 {{ font-size: 1.28rem; letter-spacing: -.025em; }}
    code {{ font: .84rem/1.55 ui-monospace, "SFMono-Regular", Consolas, monospace; color: var(--ink); }}
    .wrap {{ width: min(56rem, 100% - 32px); margin-inline: auto; }}
    header {{ background: var(--surface); border-bottom: 1px solid var(--line); }}
    .row {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
    header .row {{ min-height: 68px; padding-block: 12px; }}
    .brand {{
      flex: none; display: flex; align-items: center; gap: 7px;
      color: var(--ink); font-size: 1.75rem; line-height: 1; font-weight: 800; letter-spacing: -.06em;
    }}
    .brand svg {{ color: var(--link); }}
    .server {{ font-size: .875rem; text-align: right; }}
    .server code {{ margin-left: 8px; }}
    main {{ padding-block: clamp(16px, 4vw, 36px); }}
    section {{ padding: clamp(18px, 4vw, 30px); border: 1px solid var(--line); border-radius: 16px; background: var(--surface); }}
    .lead {{ margin-top: 6px; font-size: .94rem; }}
    .primary-button {{
      flex: none; display: inline-flex; align-items: center; justify-content: center; gap: 9px;
      min-height: 46px; padding: 9px 18px; border-radius: 10px; color: white; background: var(--blue);
      font-weight: 650; font-size: .94rem; text-decoration: none; text-align: center;
    }}
    a.primary-button:hover {{ background: #0054dc; }}
    .primary-button.disabled {{ color: var(--body); background: var(--line); }}
    .fingerprint {{ margin-top: 22px; padding: 14px 16px; border-radius: 10px; background: var(--tint); font-size: .875rem; }}
    .fingerprint strong {{ margin-right: 8px; }}
    .fingerprint code {{ display: block; margin-top: 6px; user-select: all; }}
    .certificate:has(.disabled) .fingerprint {{ display: none; }}
    .guide {{ margin-top: 18px; }}
    .tab-input {{ position: absolute; width: 1px; height: 1px; opacity: 0; }}
    .tabs {{
      display: flex; gap: 4px; padding: 4px; border-radius: 11px; background: var(--tint);
      margin: 14px 0 22px;
    }}
    .tabs label {{
      display: grid; place-items: center; flex: 1; min-height: 40px; cursor: pointer;
      border-radius: 8px; font-weight: 650; font-size: .94rem;
    }}
    .tabs label:hover {{ color: var(--link); }}
    #windows:checked ~ .tabs label[for="windows"],
    #android:checked ~ .tabs label[for="android"],
    #linux:checked ~ .tabs label[for="linux"] {{
      color: var(--link); background: var(--surface); box-shadow: 0 1px 4px #2237551a, inset 0 0 0 1px var(--line);
    }}
    a:focus-visible,
    #windows:focus-visible ~ .tabs label[for="windows"],
    #android:focus-visible ~ .tabs label[for="android"],
    #linux:focus-visible ~ .tabs label[for="linux"] {{ outline: 3px solid var(--link); outline-offset: 2px; }}
    .panel {{ display: none; }}
    #windows:checked ~ .panels .windows,
    #android:checked ~ .panels .android,
    #linux:checked ~ .panels .linux {{ display: block; }}
    ol {{ display: grid; gap: 16px; padding: 0; counter-reset: steps; list-style: none; }}
    li {{
      display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 14px;
      counter-increment: steps; font-size: .95rem;
    }}
    li::before {{
      content: counter(steps); display: grid; place-items: center; width: 28px; height: 28px;
      color: var(--link); background: var(--step); border-radius: 50%; font-weight: 700; font-size: .875rem;
    }}
    .step-content {{ padding-top: 2px; }}
    .follow-up {{ display: block; margin-top: 12px; }}
    .command {{ display: block; margin-top: 7px; padding: 10px 14px; background: var(--tint); border-radius: 8px; }}
    .note {{ margin-top: 20px; padding: 12px 16px; border-radius: 10px; color: var(--warning); background: var(--warning-bg); font-size: .9rem; }}
    footer {{ margin-top: 20px; font-size: .825rem; text-align: center; }}
    @media (max-width: 57rem) {{
      .fingerprint code {{ max-width: 48.25ch; }}
    }}
    @media (max-width: 49rem) {{
      .certificate .row {{ align-items: stretch; flex-direction: column; }}
    }}
    @media (max-width: 32rem) {{
      .wrap {{ width: calc(100% - 24px); }}
      header .row {{ min-height: 60px; gap: 8px; }}
      .brand {{ font-size: 1.45rem; gap: 4px; }}
      .server {{ font-size: .75rem; }}
      .server code {{ display: block; font-size: .75rem; margin-left: 0; }}
      .fingerprint {{ padding: 12px; margin-top: 16px; }}
      .fingerprint strong {{ display: block; }}
      .fingerprint code {{ max-width: 24.25ch; }}
      .tabs {{ gap: 2px; }}
      .tabs label {{ font-size: .84rem; }}
      li {{ gap: 10px; }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="wrap row">
      <div class="brand" aria-label="Moviu Print Server">
        <svg aria-hidden="true" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">
          <path d="M6 8V3h12v5M6 17H3V8h18v9h-3M6 13h12v8H6zM17 10.5h1"/>
        </svg>
        moviu
      </div>
      <p class="server">Servidor <code>{safe_server_url}</code></p>
    </div>
  </header>
  <main class="wrap">
    <section class="certificate">
      <div class="row">
        <div>
          <h1>Certificado local</h1>
          <p class="lead">Instálalo para conectar este dispositivo a Moviu por HTTPS.</p>
        </div>
        {download_action}
      </div>
      <div class="fingerprint">
        <strong>Huella SHA-256</strong> Comprueba que coincida con la que muestra Moviu.
        <code>{safe_fingerprint}</code>
      </div>
    </section>
    <section class="guide">
      <h2>Cómo instalarlo</h2>
      <input class="tab-input" type="radio" name="platform" id="windows" aria-controls="windows-panel" checked>
      <input class="tab-input" type="radio" name="platform" id="android" aria-controls="android-panel">
      <input class="tab-input" type="radio" name="platform" id="linux" aria-controls="linux-panel">
      <div class="tabs" role="group" aria-label="Sistema operativo">
        <label id="windows-label" for="windows">Windows</label>
        <label id="android-label" for="android">Android</label>
        <label id="linux-label" for="linux">Linux</label>
      </div>
      <div class="panels">
        <div class="panel windows" id="windows-panel" role="region" aria-labelledby="windows-label">
          <ol>
            <li><div class="step-content">Descarga <strong>moviu-ca.crt</strong> con el botón superior y abre el archivo.</div></li>
            <li><div class="step-content">Selecciona <strong>Instalar certificado</strong>. Puedes usar Usuario actual; Equipo local requerirá permisos de administrador.</div></li>
            <li><div class="step-content">Elige <strong>Colocar todos los certificados en el siguiente almacén</strong> y selecciona <strong>Entidades de certificación raíz de confianza</strong>.</div></li>
            <li><div class="step-content">Finaliza el asistente, acepta la advertencia de seguridad y reinicia el navegador.</div></li>
          </ol>
        </div>
        <div class="panel android" id="android-panel" role="region" aria-labelledby="android-label">
          <ol>
            <li><div class="step-content">Descarga <strong>moviu-ca.crt</strong>. Si Android pregunta el uso, selecciona <strong>Certificado CA</strong>.</div></li>
            <li><div class="step-content">Abre Ajustes y busca <strong>Instalar un certificado</strong>. Suele estar en Seguridad y privacidad, Más ajustes de seguridad.</div></li>
            <li><div class="step-content">Selecciona <strong>Certificado CA</strong>, confirma el aviso y abre el archivo descargado.</div></li>
            <li><div class="step-content">Asigna el nombre <strong>Moviu Local CA</strong> y reinicia Chrome o la aplicación que se conectará a Moviu.</div></li>
          </ol>
          <div class="note">Algunas aplicaciones administradas no aceptan certificados instalados por el usuario. En ese caso, su configuración de seguridad de red debe permitir esta CA.</div>
        </div>
        <div class="panel linux" id="linux-panel" role="region" aria-labelledby="linux-label">
          <ol>
            <li><div class="step-content">Descarga <strong>moviu-ca.crt</strong>.</div></li>
            <li><div class="step-content">En Debian o Ubuntu ejecuta:<code class="command">sudo cp ~/Downloads/moviu-ca.crt /usr/local/share/ca-certificates/</code></div></li>
            <li><div class="step-content">Actualiza el almacén:<code class="command">sudo update-ca-certificates</code><span class="follow-up">En Fedora copia el certificado en <code>/etc/pki/ca-trust/source/anchors/</code> y ejecuta:</span><code class="command">sudo update-ca-trust</code></div></li>
            <li><div class="step-content">Reinicia el navegador. En Firefox, si aún aparece el aviso, importa el archivo desde Privacidad y seguridad, Certificados, Autoridades.</div></li>
          </ol>
        </div>
      </div>
    </section>
    <footer>Comparte este certificado únicamente dentro de tu red de confianza. Moviu nunca publica la clave privada.</footer>
  </main>
</body>
</html>"""
