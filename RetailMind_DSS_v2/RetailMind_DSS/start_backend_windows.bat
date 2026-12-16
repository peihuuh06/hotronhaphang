@echo off
cd /d "%~dp0backend"
if not exist .venv\Scripts\activate.bat (
  echo Chua co moi truong Python. Hay chay setup_backend_windows.bat truoc.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
