@echo off
setlocal
title Digimon World patch
if not exist "%~dp0apply-patch.ps1" goto unzip
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0apply-patch.ps1" "%~1"
goto end
:unzip
echo Unzip the whole folder first, then drag your disc file onto patch.bat again.
:end
echo.
pause
