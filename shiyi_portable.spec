# -*- mode: python ; coding: utf-8 -*-
"""译界 TransLens v3.20 便携版打包（onedir）

与 shiyi.spec（onefile）的区别：
- onedir 启动快、DLL 路径稳，PySide6 + onnxruntime 更不容易出问题；
- 只带 assets 和 data/game_dict.json，**绝不打包 config.json**（里面可能有 API Key）。

用法：
    .venv\\Scripts\\pyinstaller --noconfirm --clean shiyi_portable.spec
产物：
    dist\\译界\\译界.exe
"""

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PROJ = os.path.abspath('.')

# rapidocr 的模型文件 + onnxruntime 的动态库
rapidocr_datas = collect_data_files('rapidocr_onnxruntime')
onnxrt_datas = collect_data_files('onnxruntime')

datas = [
    (os.path.join(PROJ, 'assets'), 'assets'),
    # 词典是只读资源，随包分发；缓存 db 不打包
    (os.path.join(PROJ, 'data', 'game_dict.json'), 'data'),
] + rapidocr_datas + onnxrt_datas

hiddenimports = [
    'rapidocr_onnxruntime',
    'rapidocr_onnxruntime.utils',
    'rapidocr_onnxruntime.rapid_ocr_api',
    'onnxruntime',
    'onnxruntime.capi',
    'PIL',
    'mss',
    'numpy',
    # 函数内延迟导入的模块，显式列出避免漏收
    'shiyi.ui.api_prompt',
    'shiyi.ui.collapse',
    'shiyi.ui.workshop_dialog',
    'shiyi.workshop',
] + collect_submodules('rapidocr_onnxruntime')

a = Analysis(
    [os.path.join(PROJ, 'shiyi', '__main__.py')],
    pathex=[PROJ],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tests', 'pytest', 'matplotlib', 'tkinter',
        'torch', 'torchvision', 'tensorflow', 'tensorboard',
        'pandas', 'scipy', 'sklearn', 'sympy',
        'IPython', 'jupyter', 'notebook',
        'win32com', 'pythoncom', 'pywintypes',
        'fsspec', 'pyarrow', 'openpyxl', 'xlrd',
        'PyInstaller',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='译界',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon=os.path.join(PROJ, 'assets', 'logo.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='译界',
)
