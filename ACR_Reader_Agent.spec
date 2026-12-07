# Автор: R4Y (Rimpo) 2026
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['pynput.keyboard._win32', 'pynput.mouse._win32']
hiddenimports += collect_submodules('smartcard')


a = Analysis(
    ['reader.py'],
    pathex=[],
    binaries=[],
    datas=[('app_icon.ico', '.')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pydoc', 'doctest', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets', 'PyQt6.QtQuick', 'PyQt6.QtQml', 'PyQt6.QtMultimedia', 'PyQt6.Qt3DCore', 'PyQt6.QtPdf', 'PyQt6.QtSql', 'PyQt6.QtSvg', 'PyQt6.QtDesigner', 'PyQt6.QtHelp'],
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
    name='ACR_Reader_Agent',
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
    version='version.txt',
    icon=['app_icon.ico'],
)
