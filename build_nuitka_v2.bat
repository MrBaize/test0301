@echo off
chcp 65001 >nul
echo ========================================
echo    Nuitka 编译脚本 V2
echo ========================================
echo.
echo 目标: 将 main_app.py 编译为优化的 EXE
echo 预期体积: 18-25 MB
echo 预计时间: 10-20 分钟
echo.
echo 正在开始编译...
echo.

C:\venv_minimal\Scripts\python -m nuitka ^
    --follow-imports ^
    --enable-plugin=pyqt6 ^
    --onefile ^
    --windows-console-mode=disable ^
    --assume-yes-for-downloads ^
    --jobs=4 ^
    --remove-output ^
    --output-filename=新版本_nuitka.exe ^
    main_app.py

if errorlevel 1 (
    echo.
    echo ========================================
    echo    编译失败！
    echo ========================================
    echo.
    echo 请查看上方错误信息
) else (
    echo.
    echo ========================================
    echo    编译成功！
    echo ========================================
    echo.
    if exist "新版本_nuitka.exe" (
        for %%A in ("新版本_nuitka.exe") do echo 文件大小: %%~zA 字节
        echo.
        echo 生成的文件: 新版本_nuitka.exe
        echo 位置: %CD%
    )
)

echo.
pause
