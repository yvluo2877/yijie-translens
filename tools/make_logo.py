"""导出「译界 TransLens」logo 文件

用法：
    .venv/Scripts/python.exe tools/make_logo.py

产物：
    assets/logo.png          1024x1024 透明底圆角方形（主用）
    assets/logo.ico          16/24/32/48/64/128/256 多尺寸（快捷方式 / 打包）
    assets/logo_preview.png  深浅两种背景上的预览拼图

图形本身在 `shiyi/logo.py: draw_logo()`（同时也是 assets 缺失时的回退方案），
这里只负责导出文件，改设计请改 logo.py。
"""

import os
import sys

from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shiyi.config import PROJECT_ROOT  # noqa: E402
from shiyi.logo import draw_logo  # noqa: E402

S = 1024


def make_preview(pix, out_path):
    """深 / 浅两种背景上的预览，方便肉眼判断"""
    pad = int(S * 0.12)
    cell = S + pad * 2
    canvas = QPixmap(cell * 2, cell)
    canvas.fill(QColor('#F4F7FB'))
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.fillRect(0, 0, cell, cell, QColor('#F4F7FB'))
    p.fillRect(cell, 0, cell, cell, QColor('#0B1220'))
    p.drawPixmap(pad, pad, pix)
    p.drawPixmap(cell + pad, pad, pix)
    p.end()
    canvas.save(out_path, 'PNG')


def main():
    _app = QApplication.instance() or QApplication([])   # QPixmap 必须在 QApplication 之后用

    out_dir = os.path.join(PROJECT_ROOT, 'assets')
    pix = draw_logo(S)

    png_path = os.path.join(out_dir, 'logo.png')
    pix.save(png_path, 'PNG')
    print('saved', png_path)

    # 多尺寸 ico（Qt 不便写多尺寸 ico，用 PIL 打包）
    try:
        from PIL import Image
        img = Image.open(png_path).convert('RGBA')
        ico_path = os.path.join(out_dir, 'logo.ico')
        img.save(ico_path, format='ICO',
                 sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                        (64, 64), (128, 128), (256, 256)])
        print('saved', ico_path)
    except Exception as e:      # noqa: BLE001
        print('ICO 生成失败（不影响 png 使用）:', e)

    preview = os.path.join(out_dir, 'logo_preview.png')
    make_preview(pix, preview)
    print('saved', preview)


if __name__ == '__main__':
    main()
