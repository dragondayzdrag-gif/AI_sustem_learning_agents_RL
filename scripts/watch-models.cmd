@echo off
setlocal
chcp 65001 >nul
set "player=%~dp0..\Builds\Windows\TanksAI.exe"
set "database=%~dp0..\data\tanksai.db"
if not exist "%player%" (
    echo Не найдена Windows-сборка TanksAI в Builds\Windows.
    pause
    exit /b 1
)
if not exist "%database%" (
    echo В data\tanksai.db пока нет базы экспериментов.
    pause
    exit /b 1
)
start "" "%player%" --db "%database%"
