@echo off
cd /d "%~dp0"
rem Permite conexoes de outros dispositivos da rede local
set "SIGAE_HOST=0.0.0.0"
echo Iniciando SIGAE WEB para acesso pela rede local...
py app.py
pause
