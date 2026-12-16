@echo off
setlocal
cd /d "%~dp0backend"
py -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
python -m app.seed_demo
pause
