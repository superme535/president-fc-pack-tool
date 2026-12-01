# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH)

a = Analysis(
    [str(root / 'presfc.py')],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(root / 'presfc_pack' / 'skill_template.md'), 'presfc_pack')],
    hiddenimports=['presfc_pack.mcp_server', 'presfc_pack.http_server', 'PIL.PngImagePlugin',
                   'PIL.JpegImagePlugin', 'PIL.WebPImagePlugin', 'PIL.BmpImagePlugin', 'PIL.GifImagePlugin'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'numpy', 'unittest', 'pydoc', 'test'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PresidentFC-PackTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(root / 'version_info.txt'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PresidentFC-PackTool',
)
