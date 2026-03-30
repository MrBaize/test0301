# -*- mode: python ; coding: utf-8 -*-
"""
更激进的 PyInstaller 配置 - 目标 < 20MB
使用单文件模式 + 激进排除 + 虚拟环境最小化
"""

import sys
from pathlib import Path

# 获取源文件路径
project_dir = Path(r'C:\Users\xiaob\Desktop\新版本1.1')
main_script = project_dir / 'main_app.py'

block_cipher = None

# 更激进的排除列表
excludes = [
    # ==================== 测试和开发工具 ====================
    'pytest', 'unittest', 'test', 'tests', 'doctest', 'pdb',
    'profile', 'pstats', 'timeit', 'trace', 'tracemalloc',

    # ==================== 数据科学库 ====================
    'numpy', 'pandas', 'matplotlib', 'scipy', 'sklearn',
    'sklearn', 'skimage', 'PIL', 'PIL.Image', 'cv2',
    'tensorflow', 'torch', 'keras', 'jax', 'h5py',
    'nltk', 'spacy', 'gensim', 'pyarrow',

    # ==================== Web框架 ====================
    'flask', 'django', 'tornado', 'aiohttp', 'httpx',
    'fastapi', 'starlette', 'uvicorn', 'gunicorn',

    # ==================== 数据库 ====================
    'sqlalchemy', 'pymysql', 'psycopg2', 'sqlite3',
    'redis', 'pymongo', 'elasticsearch',

    # ==================== 网络爬虫 ====================
    'scrapy', 'beautifulsoup4', 'bs4', 'selenium',
    'requests', 'urllib3', 'lxml', 'html5lib',

    # ==================== 文档处理 ====================
    'markdown', 'docutils', 'sphinx', 'jinja2', 'mako',
    'PyPDF2', 'pypdf', 'openpyxl', 'xlrd', 'xlwt',

    # ==================== 系统工具 ====================
    'psutil', 'watchdog', 'paramiko', 'fabric',
    'subprocess32', 'shutil', 'distutils',

    # ==================== 不需要的标准库模块 ====================
    'email', 'email.mime', 'email.utils', 'email.header',
    'http.server', 'http.client', 'http.cookies', 'http.cookiejar',
    'xmlrpc', 'xmlrpc.client', 'xmlrpc.server',
    'pydoc', 'pydoc_data',
    'multiprocessing', 'concurrent.futures',
    'asyncio', 'asyncore', 'asynchat',

    # ==================== 不需要的 Qt 模块（大幅精简）====================
    'PyQt6.Qt3D', 'PyQt6.Qt3DAnimation', 'PyQt6.Qt3DCore', 'PyQt6.Qt3DExtras',
    'PyQt6.Qt3DInput', 'PyQt6.Qt3DRender', 'PyQt6.Qt3DLogic', 'PyQt6.Qt3DQuick',
    'PyQt6.Qt3DQuickExtras', 'PyQt6.Qt3DQuickAnimation', 'PyQt6.Qt3DQuickRender',
    'PyQt6.QtBluetooth', 'PyQt6.QtCharts', 'PyQt6.QtConcurrent',
    'PyQt6.QtDataVisualization', 'PyQt6.QtDesigner', 'PyQt6.QtHelp',
    'PyQt6.QtLocation', 'PyQt6.QtMultimedia', 'PyQt6.QtMultimediaWidgets',
    'PyQt6.QtNetworkAuth', 'PyQt6.QtNfc', 'PyQt6.QtOpenGL', 'PyQt6.QtOpenGLWidgets',
    'PyQt6.QtPositioning', 'PyQt6.QtPrintSupport', 'PyQt6.QtQml',
    'PyQt6.QtQmlModels', 'PyQt6.QtQuick', 'PyQt6.QtQuick3D',
    'PyQt6.QtQuickControls2', 'PyQt6.QtQuickWidgets', 'PyQt6.QtRemoteObjects',
    'PyQt6.QtScript', 'PyQt6.QtScriptTools', 'PyQt6.QtScxml',
    'PyQt6.QtSensors', 'PyQt6.QtSerialPort', 'PyQt6.QtSql', 'PyQt6.QtSvg',
    'PyQt6.QtSvgWidgets', 'PyQt6.QtTest', 'PyQt6.QtTextToSpeech',
    'PyQt6.QtUiTools', 'PyQt6.QtWebChannel', 'PyQt6.QtWebEngine',
    'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets', 'PyQt6.QtWebSockets',
    'PyQt6.QtXml', 'PyQt6.QtXmlPatterns', 'PyQt6.QtNetwork',
    'PyQt6.QtWebEngineQuick', 'PyQt6.QtDesigner',

    # ==================== 加密和压缩库 ====================
    'cryptography', 'pyopenssl', 'ssl', 'hashlib', 'hmac',
    'zipfile', 'tarfile', 'gzip', 'bz2', 'lzma',
    'pyzstd', 'brotli', 'zstandard',

    # ==================== 其他 ====================
    'yaml', 'pyyaml', 'toml', 'tomli', 'configparser',
    'jsonschema', 'jsonlines', 'ujson', 'orjson',
]

a = Analysis(
    [str(main_script)],
    pathex=[str(project_dir)],
    binaries=[],
    datas=[],
    hiddenimports=[
        # 只包含核心 Qt 模块
        'PyQt6.QtCore',
        'PyQt6.QtGui',
        'PyQt6.QtWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
    optimize=2,  # 最高优化级别
)

# 激进过滤二进制文件和数据
a.binaries = [x for x in a.binaries if not any(skip in x[0].lower() for skip in [
    'mediaservice', 'printsupport', 'sensors', 'bearer',
    'qtdirect', 'qml', 'quick', '3d', 'charts',
    'designer', 'help', 'location', 'multimedia',
    'networkauth', 'nfc', 'printsupport', 'svg',
    'webengine', 'webchannel', 'xml', 'xmlpatterns'
])]

a.datas = [x for x in a.datas if not any(skip in x[0].lower() for skip in [
    'mediaservice', 'printsupport', 'sensors', 'bearer',
    'qtdirect', 'qml', 'quick', '3d', 'charts',
    'designer', 'help', 'location', 'multimedia',
    'networkauth', 'nfc', 'printsupport', 'svg',
    'webengine', 'webchannel', 'xml', 'xmlpatterns'
])]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher, level=2)

# 单文件模式 - 体积更小
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='新版本',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,      # 去除符号表
    upx=True,        # 启用 UPX 压缩
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project_dir / 'xiaobaize.ico') if (project_dir / 'xiaobaize.ico').exists() else None,
)
