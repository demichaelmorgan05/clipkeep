@echo off
cd /d "%~dp0"
where ffmpeg >nul 2>nul || (echo ffmpeg is not installed. Run: winget install Gyan.FFmpeg & pause & exit /b 1)
if not exist .venv python -m venv .venv
.venv\Scripts\pip install -q -U -r requirements.txt
echo Open http://localhost:8000
.venv\Scripts\python app.py
