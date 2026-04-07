@echo off
cd /d "%~dp0"
call venv\Scripts\activate
python audio_switcher.py
pause
