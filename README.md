# 新版本 1.1

## 下载说明

### 方式 1: GitHub Releases（推荐）
1. 进入 [Releases](../../releases) 页面
2. 下载最新版本的压缩包
3. 解压后直接运行 `新版本.exe`

### 方式 2: 直接下载
- [新版本.zip](dist/新版本.zip) - 压缩包格式（需要 Git LFS）

## 运行要求
- Windows 10/11
- 无需安装 Python

## 功能特性
- PyQt6 图形界面
- 设备管理
- 数据传输
- 脚本编辑
- 测试执行
- 数据统计

## 开发
```bash
# 安装依赖
pip install -r requirements.txt

# 运行程序
python main_app.py
```

## 打包
```bash
# 使用 PyInstaller 打包
pyinstaller optimized_singlefile.spec

# 或使用 Nuitka 编译
build_nuitka_v3.bat
```
