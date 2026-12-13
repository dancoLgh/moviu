# -*- mode: python ; coding: utf-8 -*-

import sys

# pywintypes imports win32timezone from native code when converting the
# Submitted timestamp on the first real JOB_INFO_1 returned by EnumJobs.
hiddenimports = ["PIL._tkinter_finder"]
if sys.platform == "win32":
    hiddenimports.append("win32timezone")

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("moviu_server/assets/moviu-isotipo.png", "moviu_server/assets"),
        ("moviu_server/assets/moviu-isotipo.ico", "moviu_server/assets"),
        ("moviu_server/assets/NotoSans-Regular.ttf", "moviu_server/assets"),
        ("moviu_server/assets/NotoSans-Bold.ttf", "moviu_server/assets"),
        ("moviu_server/assets/NotoSansMono-Regular.ttf", "moviu_server/assets"),
        ("moviu_server/assets/Noto-LICENSE.txt", "moviu_server/assets"),
        ("moviu_server/assets/Code-LICENSES.txt", "moviu_server/assets"),
        ("CHANGELOG.md", "."),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MoviuPrintServer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon="moviu_server/assets/moviu-isotipo.ico",
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
