@echo off
chcp 65001 >nul
echo ========================================
echo    Nuitka 编译脚本
echo ========================================
echo.
echo 目标: 将 main_app.py 编译为优化的 EXE
echo 预期体积: 15-25 MB
echo 预计时间: 15-30 分钟
echo.
echo 正在开始编译...
echo.

C:\venv_minimal\Scripts\python -m nuitka ^
    --follow-imports ^
    --enable-plugin=pyqt6 ^
    --onefile ^
    --windows-disable-console ^
    --assume-yes-for-downloads ^
    --jobs=4 ^
    --lto=yes ^
    --remove-output ^
    --output-filename=新版本_nuitka.exe ^
    main_app.py

echo.
echo ========================================
echo    编译完成！
echo ========================================
echo.
echo 生成的文件: 新版本_nuitka.exe
echo 位置: %CD%
echo.
pause
