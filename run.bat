@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

title LiveAtlas Campus Exporter

where py >nul 2>&1
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 创建虚拟环境 .venv ...
    %PY% -m venv .venv || goto :fail
)

".venv\Scripts\python.exe" -c "import flask,numpy,PIL,scipy,numba" >nul 2>&1
if %errorlevel% neq 0 (
    echo [2/3] 安装依赖 ...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)

echo [3/3] 启动导出器： http://127.0.0.1:8780
".venv\Scripts\python.exe" -m waitress --host=127.0.0.1 --port=8780 --threads=8 --max-request-body-size=4294967296 app:app
goto :eof

:fail
echo.
echo 启动失败，请检查 Python 3.10+ 与网络。
pause
