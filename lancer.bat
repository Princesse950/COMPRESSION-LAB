@echo off
title CompressLab
cd /d "%~dp0"

set "PY="
for %%V in (3.13 3.12 3.11 3.14 3.10) do (
  if not defined PY (
    py -%%V -c "import tkinter" >nul 2>nul && set "PY=py -%%V"
  )
)
if not defined PY (
  where python >nul 2>nul && python -c "import tkinter" >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython

echo Python utilise : %PY%

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creation de l'environnement...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)

".venv\Scripts\python.exe" -c "import numpy, PIL, imageio_ffmpeg" >nul 2>nul
if errorlevel 1 (
  echo [2/3] Installation des dependances, patientez...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)

echo [3/3] Lancement de CompressLab...
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto fail
exit /b 0

:nopython
echo.
echo Aucun Python avec Tkinter n'a ete trouve.
echo Installez Python 3.12 ou 3.13 depuis https://www.python.org/downloads/
echo en gardant "tcl/tk and IDLE" coche et "Add python.exe to PATH".
goto end

:fail
echo.
echo Une erreur est survenue. Lisez les messages ci-dessus.
echo Si l'installation a echoue, supprimez le dossier .venv puis relancez.
echo Si le probleme vient des paquets, installez Python 3.12 ou 3.13.

:end
echo.
pause
