@REM Автор: R4Y (Rimpo) 2026
@echo off
chcp 65001 > nul

set "APP_VER=unknown"
for /f "usebackq delims=" %%v in (`python -c "import re; t=open('version.txt', encoding='utf-8').read(); m=re.search(r'ProductVersion[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)', t); print(m.group(1) if m else 'unknown')"`) do set "APP_VER=%%v"

echo Сборка ACR Reader Agent v%APP_VER% (Windows x64)

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller --noconsole ^
    --onefile ^
    --clean ^
    --icon="app_icon.ico" ^
    --add-data "app_icon.ico;." ^
    --version-file="version.txt" ^
    --hidden-import="pynput.keyboard._win32" ^
    --hidden-import="pynput.mouse._win32" ^
    --collect-submodules="smartcard" ^
    --exclude-module="tkinter" ^
    --exclude-module="unittest" ^
    --exclude-module="pydoc" ^
    --exclude-module="doctest" ^
    --exclude-module="PyQt6.QtWebEngineCore" ^
    --exclude-module="PyQt6.QtWebEngineWidgets" ^
    --exclude-module="PyQt6.QtQuick" ^
    --exclude-module="PyQt6.QtQml" ^
    --exclude-module="PyQt6.QtMultimedia" ^
    --exclude-module="PyQt6.Qt3DCore" ^
    --exclude-module="PyQt6.QtPdf" ^
    --exclude-module="PyQt6.QtSql" ^
    --exclude-module="PyQt6.QtSvg" ^
    --exclude-module="PyQt6.QtDesigner" ^
    --exclude-module="PyQt6.QtHelp" ^
    --name="ACR_Reader_Agent" ^
    reader.py

if exist "dist\ACR_Reader_Agent.exe" (
    echo [УСПЕХ] Сборка v%APP_VER% завершена: dist\ACR_Reader_Agent.exe
) else (
    echo [ОШИБКА] Не удалось собрать исполняемый файл.
)
pause