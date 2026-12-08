@echo off
cd /d "%~dp0"

set "APP="
for %%f in ("*.pyw") do if not defined APP set "APP=%%~ff"

if not defined APP (
    echo 找不到 .pyw 启动文件，请确认文件完整。
    pause
    exit /b 1
)

py -3 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
    start "" pyw "%APP%"
    exit /b 0
)

python -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
    start "" pythonw "%APP%"
    exit /b 0
)

echo.
echo   没有找到带 tkinter 的 Python，界面起不来。
echo.
echo   办法一：重装官方 Python 时勾选 "tcl/tk and IDLE"
echo   办法二：先把 Python 加进 PATH，再双击这个文件
echo.
echo   命令行版照样能用：
echo     python cli.py inspect "D:/Projects/某项目"
echo     python cli.py rename  "D:/Projects/旧名"  新名字
echo.
pause
