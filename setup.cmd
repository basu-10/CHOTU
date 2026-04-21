@echo off
echo Setting up 1_with_gui_modular virtual environment...
cd /d %~dp0

if not exist .venv (
    python -m venv .venv
    echo Virtual environment created.
)

call .venv\Scripts\activate.bat
echo Installing dependencies...
pip install -r requirements.txt

echo.
echo Setup complete. Run start_agent_gui.cmd to launch the app.
pause
