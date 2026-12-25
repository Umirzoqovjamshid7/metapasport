@echo off
rem Meta Travel botini Windowsda ishga tushirish (ikki marta bosing)
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (
    echo venv topilmadi, o'rnatilmoqda...
    py -3.12 -m venv venv || python -m venv venv
    venv\Scripts\python.exe -m pip install -r requirements.txt
)
if not exist .env (
    copy .env.example .env >nul
    echo .env yaratildi. Uni to'ldirib, qayta ishga tushiring.
    notepad .env
    pause
    exit /b
)
venv\Scripts\python.exe main.py
pause
