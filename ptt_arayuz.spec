# -*- mode: python ; coding: utf-8 -*-
# ptt_arayuz.spec — PyInstaller tanımı: ptt_arayuz.py -> dist/AKRAD_PTT_Kontrol.exe.
# Derleme: python -m PyInstaller --noconfirm ptt_arayuz.spec (AGENTS.md §2). Bağlantı: ptt_arayuz.py.


a = Analysis(
    ['ptt_arayuz.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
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
    name='AKRAD_PTT_Kontrol',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
