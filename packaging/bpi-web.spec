# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for BPi VIF Manager Web (windowed one-file exe).

Build from the project root:
    .build-venv\\Scripts\\python.exe packaging\\build_exe.py
"""

from pathlib import Path

PROJECT = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is injected by PyInstaller

HIDDENIMPORTS = [
    # uvicorn resolves these dynamically via import strings
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "anyio._backends._asyncio",
    # python-multipart is imported lazily by FastAPI for file uploads
    "multipart",
    "python_multipart",
]

a = Analysis(
    [str(PROJECT / "packaging" / "entry_web.py")],
    pathex=[str(PROJECT / "src")],
    binaries=[],
    datas=[
        (
            str(PROJECT / "src" / "bpi_vif_manager" / "webapp" / "static"),
            "bpi_vif_manager/webapp/static",
        ),
    ],
    hiddenimports=HIDDENIMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6", "PyQt5", "tkinter", "matplotlib", "numpy", "pandas"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="bpi-vif-manager-web",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed: double-click UX, logs go to ~/.bpi-vif-manager-web.log
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    runtime_tmpdir=".",  # extract beside the exe (works when %TEMP% is restricted)
)
