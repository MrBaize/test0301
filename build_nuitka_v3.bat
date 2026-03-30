@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ========================================
echo    Nuitka 编译脚本 V3 - 自动重试版
echo ========================================
echo.
echo 目标: 将 main_app.py 编译为优化的 EXE
echo 预期体积: 18-25 MB
echo 预计时间: 10-20 分钟
echo.

:: 清理可能的残留文件
echo [1/4] 清理缓存和临时文件...
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM gcc.exe >nul 2>&1
rd /S /Q "C:\Users\xiaob\AppData\Local\Nuitka\Nuitka\Cache\DOWNLOAD" >nul 2>&1
rd /S /Q "build" >nul 2>&1
del /Q "*.build" >nul 2>&1
echo 缓存清理完成

:: 检查依赖
echo.
echo [2/4] 检查依赖...
C:\venv_minimal\Scripts\pip show zstandard >nul 2>&1
if errorlevel 1 (
    echo 正在安装 zstandard...
    C:\venv_minimal\Scripts\pip install zstandard
)

:: 编译
echo.
echo [3/4] 开始编译 (这可能需要 10-20 分钟)...
echo.

C:\venv_minimal\Scripts\python -m nuitka ^
    --follow-imports ^
    --enable-plugin=pyqt6 ^
    --onefile ^
    --windows-console-mode=disable ^
    --assume-yes-for-downloads ^
    --jobs=4 ^
    --output-filename=新版本_nuitka.exe ^
    main_app.py

if errorlevel 1 (
    echo.
    echo ========================================
    echo    编译失败！
    echo ========================================
    echo.
    echo 常见解决方案:
    echo 1. 关闭所有 Python 进程后重试
    echo 2. 重启电脑后重试
    echo 3. 检查防火墙是否拦截了下载
    echo 4. 查看错误日志: nuitka-crash-report.xml
    echo.
) else (
    echo.
    echo [4/4] 编译结果检查...
    if exist "新版本_nuitka.exe" (
        echo ========================================
        echo    编译成功！
        echo ========================================
        echo.
        for %%A in ("新版本_nuitka.exe") do (
            set size=%%~zA
            set /a sizeMB=!size!/1048576
            echo 文件大小: !sizeMB! MB (%%~zA 字节)
        )
        echo.
        echo 生成的文件: 新版本_nuitka.exe
        echo 位置: %CD%
        echo.
        echo 提示: 如果文件大小超过 25MB,
        echo 请尝试使用 PyInstaller 的 34.5 MB 版本
    ) else (
        echo 错误: 未找到生成的 exe 文件
    )
)

echo.
pause
