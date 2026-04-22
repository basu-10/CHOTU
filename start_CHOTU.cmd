@echo off
cd /d %~dp0

if not exist .venv (
    echo ERROR: Virtual environment not found.
    echo Please run setup.cmd first.
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python main.py
if errorlevel 1 (
    echo.
    echo CHOTU exited with an error. See above for details.
    pause
)
