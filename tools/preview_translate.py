"""离线预览：截取 Steam 窗口 -> OCR -> 翻译 -> 把译文画回原位

用法：
    .venv\\Scripts\\python.exe tools\\preview_translate.py

生成 preview.png，用于在不启动实时覆盖层的情况下检查识别/翻译效果。
"""
import os
import sys
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont
from rapidocr_onnxruntime import RapidOCR

from shiyi.capture import (find_steam_window, get_window_rect, capture_region,
                           capture_window)
from shiyi.dxgi_capture import capture_region_dxgi, is_available as dxgi_available
from shiyi.translation import translate_one

MAX_ITEMS = 8          # 预览最多翻译多少块，避免免费接口太慢
FONT_PATH = r'C:\Windows\Fonts\msyh.ttc'


def main():
    found = find_steam_window()
    if not found:
        print('未找到 Steam 窗口，请先打开 Steam')
        return 1
    hwnd, title = found
    x, y, w, h = get_window_rect(hwnd)
    print(f'窗口: {title} hwnd={hwnd} rect={x},{y},{w},{h}')

    img = capture_window(hwnd)
    if img is None and dxgi_available():
        img = capture_region_dxgi(x, y, w, h)
    if img is None:
        img = capture_region(x, y, w, h)

    # OCR
    hh, ww = img.shape[:2]
    scale = min(1.0, 1152 / max(ww, 1))
    ocr_img = cv2.resize(img, (int(ww * scale), int(hh * scale))) if scale < 1 else img
    result, _ = RapidOCR()(np.ascontiguousarray(ocr_img))
    print(f'OCR 识别到 {len(result or [])} 块文本')

    # 选内容区（跳过顶部导航）并限制数量
    items = []
    for item in (result or []):
        if not item or len(item) < 2:
            continue
        box, text = item[0], item[1].strip()
        if len(text) < 3:
            continue
        cy = sum(p[1] for p in box) / len(box) / scale
        if cy < 80:  # 顶部菜单/地址栏
            continue
        items.append(([[p[0] / scale, p[1] / scale] for p in box], text))
        if len(items) >= MAX_ITEMS:
            break

    # 翻译
    translated = []
    for box, text in items:
        tr = translate_one(text, 'auto', 'zh-CN', 'mymemory')
        translated.append((box, text, tr))
        print(f'  {text[:40]!r} -> {tr[:40]!r}')

    # 画回原位
    pil = Image.fromarray(img)
    draw = ImageDraw.Draw(pil, 'RGBA')
    font = ImageFont.truetype(FONT_PATH, 18)
    for box, text, tr in translated:
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
        draw.rectangle([x1, y1, x2, y2], fill=(255, 255, 255, 225), outline=(74, 144, 226, 255), width=2)
        # 自动换行
        max_w = max(40, x2 - x1 - 8)
        line, lines = '', []
        for ch in tr:
            if draw.textlength(line + ch, font=font) > max_w:
                lines.append(line); line = ch
            else:
                line += ch
        if line:
            lines.append(line)
        ty = y1 + 2
        for ln in lines[:4]:
            draw.text((x1 + 4, ty), ln, font=font, fill=(20, 30, 40, 255))
            ty += 20

    out = os.path.join(ROOT, 'preview.png')
    pil.save(out)
    with open(os.path.join(ROOT, 'preview.json'), 'w', encoding='utf-8') as f:
        json.dump([{'src': t, 'dst': d} for _, t, d in translated], f, ensure_ascii=False, indent=2)
    print('已保存', out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
