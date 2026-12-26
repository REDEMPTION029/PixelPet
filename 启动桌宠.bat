@echo off
setlocal
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0pet.py" %*
    exit /b 0
)
where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw -3 "%~dp0pet.py" %*
    exit /b 0
)
where python >nul 2>&1
if %errorlevel%==0 (
    start "" python "%~dp0pet.py" %*
    exit /b 0
)
echo Python 3 was not found in PATH. Please install Python 3 or run the packaged PixelPet exe.
pause
exit /b 1
