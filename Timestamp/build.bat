@echo off
REM Builds "Timestamp.exe" (one file, works offline) into the dist folder.
REM Needs Python 3.10+ for Windows (python.org) with tkinter.
cd /d "%~dp0"
python -m pip install -r requirements.txt || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "Timestamp" --icon icon.ico --version-file version_info.txt ^
  --add-data "fonts;fonts" --add-data "icon.ico;." ^
  --collect-all tkinterdnd2 --collect-all pillow_heif ^
  main.py || exit /b 1
echo.
echo Built: dist\Timestamp.exe
