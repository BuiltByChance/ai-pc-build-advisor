@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set "APP_PYTHON=%CD%\.venv\Scripts\python.exe"

if not exist ".env" (
    copy ".env.example" ".env" >nul
    if errorlevel 1 goto failed
    echo Created .env. The offline demo works without an API key.
    echo To enable the AI Agent, edit .env with your own API key and restart.
)

if exist "%APP_PYTHON%" goto dependencies
echo Creating Python 3.12 virtual environment...
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if not errorlevel 1 (
    python -m venv .venv
    if not errorlevel 1 if exist "%APP_PYTHON%" goto dependencies
)
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    if not errorlevel 1 if exist "%APP_PYTHON%" goto dependencies
)
rem Reuse the development machine's Python only to create a project environment.
if exist "..\..\work\.venv\Scripts\python.exe" (
    "..\..\work\.venv\Scripts\python.exe" -m venv .venv
    if not errorlevel 1 if exist "%APP_PYTHON%" goto dependencies
)
echo Python 3.12 was not found. Install it from https://www.python.org/downloads/ and run this file again.
goto failed

:dependencies
fc /b "requirements.txt" ".venv\installed-requirements.txt" >nul 2>&1
if errorlevel 1 goto install
"%APP_PYTHON%" -c "import streamlit,langchain,langchain_chroma,langchain_openai,langgraph.checkpoint.sqlite,dotenv,openpyxl,reportlab,pypdf,altair,pandas" >nul 2>&1
if not errorlevel 1 goto launch

:install
echo Installing project dependencies. The first launch may take several minutes...
"%APP_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
copy /y "requirements.txt" ".venv\installed-requirements.txt" >nul
if errorlevel 1 goto failed

:launch
echo Starting AI PC Build Advisor. Open the Local URL printed below.
"%APP_PYTHON%" -m streamlit run app.py --server.address=127.0.0.1 --server.headless=false
if errorlevel 1 goto failed
exit /b 0

:failed
echo Startup failed. Review the error above and try again.
pause
exit /b 1
