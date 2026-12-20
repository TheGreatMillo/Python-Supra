@echo off
rem Double-click this file to start Python Supra (works even if .pyw files aren't linked to Python).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw "%~dp0main.py" %* & exit /b 0)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0main.py" %* & exit /b 0)
where py >nul 2>nul && (py "%~dp0main.py" %* & exit /b 0)
python "%~dp0main.py" %*
if errorlevel 1 (
  echo.
  echo Python Supra could not start. Make sure Python is installed, then run:
  echo     python -m pip install -r requirements.txt
  pause
)
