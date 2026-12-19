@echo off
title Crypto Trading Bot Interface
echo =======================================================
echo    Iniciando Servidor Web do Crypto Trading Bot
echo    Acesse no PC: http://localhost:8000
echo    Acesse no Celular/iPhone: http://192.168.1.2:8000
echo =======================================================
cd /d "%~dp0"
call .\venv\Scripts\activate.bat
start http://localhost:8000
python web_app.py
pause
