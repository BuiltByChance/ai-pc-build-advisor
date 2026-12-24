@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if exist ".venv\Scripts\python.exe" (
    set "APP_PYTHON=%CD%\.venv\Scripts\python.exe"
    goto check
)
if exist "..\..\work\.venv\Scripts\python.exe" (
    set "APP_PYTHON=%CD%\..\..\work\.venv\Scripts\python.exe"
    goto check
)
echo Creating Python 3.12 virtual environment...
py -3.12 -m venv .venv
if errorlevel 1 (
    echo Please install Python 3.12 from python.org and run this file again.
    pause
    exit /b 1
)
set "APP_PYTHON=%CD%\.venv\Scripts\python.exe"
:check
"%APP_PYTHON%" -c "import streamlit,langchain,langchain_chroma,langchain_openai,langgraph.checkpoint.sqlite,dotenv,openpyxl,reportlab,pypdf" >nul 2>&1
if errorlevel 1 (
    "%APP_PYTHON%" -m pip install -r requirements.txt
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
"%APP_PYTHON%" -m streamlit run app.py --server.headless=false
pause
