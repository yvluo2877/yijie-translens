"""Logo 加载与生成"""

import os
from functools import lru_cache

from PySide6.QtCore import Qt, QRect, QPointF, QRectF
from PySide6.QtGui import (QFont, QIcon, QPixmap, QPainter, QColor, QPen,
                         QBrush, QLinearGradient, QImage, QPainterPath,
                         QRadialGradient)

from shiyi.config import RES_DIR


# ---------------------------------------------------------------- 绘制
# 「译界 TransLens」logo 设计语义：
#   圆环   = 透镜 / 镜头，取景屏幕
#   ⇄     = 两种语言互译
#   青色弧 = 实时扫描高光
#   四角角标 = 屏幕识别框（与界面里的 HUD 角标呼应）

_LOGO_S = 1024                      # 设计坐标边长
_BLUE_DEEP = QColor('#081A3F')
_BLUE_MID = QColor('#123C8C')
_BLUE_BRIGHT = QColor('#2F80FF')
_CYAN = QColor('#5FE3FF')


def _stroke(color, width, cap=Qt.RoundCap):
    pen = QPen(color, width)
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def draw_logo(size=_LOGO_S):
    """绘制透明底圆角方形 logo，返回 QPixmap。

    以 1024 为设计坐标，任意 size 等比缩放。
    """
    S = _LOGO_S
    C = S / 2
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / S, size / S)

    # 1. 底板：圆角方形 + 对角渐变
    radius = S * 0.22
    plate = QPainterPath()
    plate.addRoundedRect(QRectF(0, 0, S, S), radius, radius)
    lg = QLinearGradient(0, 0, S, S)
    lg.setColorAt(0.0, _BLUE_DEEP)
    lg.setColorAt(0.55, _BLUE_MID)
    lg.setColorAt(1.0, _BLUE_BRIGHT)
    p.fillPath(plate, QBrush(lg))

    p.save()
    p.setClipPath(plate)

    # 2. 左上柔光
    rg = QRadialGradient(QPointF(S * 0.24, S * 0.20), S * 0.62)
    rg.setColorAt(0.0, QColor(110, 210, 255, 105))
    rg.setColorAt(0.55, QColor(110, 210, 255, 22))
    rg.setColorAt(1.0, QColor(110, 210, 255, 0))
    p.fillRect(QRectF(0, 0, S, S), QBrush(rg))

    # 3. 极淡点阵（科幻纹理，缩到 32px 基本不可见）
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(255, 255, 255, 16)))
    step = S * 0.0625
    dot_r = S * 0.0052
    y = step * 1.5
    while y < S:
        x = step * 1.5
        while x < S:
            p.drawEllipse(QPointF(x, y), dot_r, dot_r)
            x += step
        y += step
    p.restore()

    # 4. 四角识别框角标
    inset, arm, lw = S * 0.105, S * 0.085, S * 0.020
    p.setPen(_stroke(QColor(255, 255, 255, 92), lw, Qt.FlatCap))
    for sx, sy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        ox = inset if sx == 0 else S - inset
        oy = inset if sy == 0 else S - inset
        dx = arm if sx == 0 else -arm
        dy = arm if sy == 0 else -arm
        path = QPainterPath()
        path.moveTo(ox + dx, oy)
        path.lineTo(ox, oy)
        path.lineTo(ox, oy + dy)
        p.drawPath(path)

    # 5. 透镜圆环 + 青色扫描弧
    ring_r, ring_w = S * 0.285, S * 0.052
    p.setBrush(Qt.NoBrush)
    p.setPen(_stroke(QColor('#FFFFFF'), ring_w, Qt.FlatCap))
    p.drawEllipse(QPointF(C, C), ring_r, ring_r)
    p.setPen(_stroke(_CYAN, ring_w, Qt.FlatCap))
    p.drawArc(QRectF(C - ring_r, C - ring_r, ring_r * 2, ring_r * 2),
              -78 * 16, -46 * 16)

    # 6. 双向箭头 ⇄
    half, gap, bar = S * 0.130, S * 0.072, S * 0.050
    head, head_len = S * 0.118, S * 0.108

    def arrow(y_pos, direction, color):
        p.setPen(_stroke(color, bar))
        x_tail = C - direction * half
        x_tip = C + direction * half
        p.drawLine(QPointF(x_tail, y_pos),
                   QPointF(x_tip - direction * head_len * 0.55, y_pos))
        tri = QPainterPath()
        tri.moveTo(QPointF(x_tip, y_pos))
        tri.lineTo(QPointF(x_tip - direction * head_len, y_pos - head / 2))
        tri.lineTo(QPointF(x_tip - direction * head_len, y_pos + head / 2))
        tri.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(color))
        p.drawPath(tri)

    arrow(C - gap, +1, QColor('#FFFFFF'))
    arrow(C + gap, -1, _CYAN)

    p.end()
    return pixmap


def generate_logo(size=64):
    """生成「译界」logo（assets/logo.png 缺失时的回退方案）"""
    return QIcon(draw_logo(size))


def _trim_transparent(pixmap, alpha_thresh=5):
    """裁剪掉透明边缘，只保留有效内容区域。

    alpha_thresh=5: 允许半透明的边缘像素（抗锯齿羽化）被保留，
    比之前的 10 更不激进，避免裁掉主体的羽化边缘。
    """
    img = pixmap.toImage().convertToFormat(QImage.Format_RGBA8888)
    h, w = img.height(), img.width()
    if w <= 0 or h <= 0:
        return pixmap
    bpl = img.bytesPerLine()
    raw_bytes = bytes(img.bits())
    # 快速通道：四边只要有一处可见像素，边界框就是整张图，无需裁剪。
    # 这样自带边框内容的 logo 不必同步导入 numpy 并扫描整张 1024px 图。
    if (any(raw_bytes[x * 4 + 3] > alpha_thresh for x in range(w))
            or any(raw_bytes[(h - 1) * bpl + x * 4 + 3] > alpha_thresh for x in range(w))
            or any(raw_bytes[y * bpl + 3] > alpha_thresh for y in range(h))
            or any(raw_bytes[y * bpl + (w - 1) * 4 + 3] > alpha_thresh for y in range(h))):
        return pixmap

    import numpy as np
    raw = np.frombuffer(raw_bytes, dtype=np.uint8).reshape(h, bpl)
    arr = raw[:, :w * 4].reshape(h, w, 4)
    ys, xs = np.nonzero(arr[:, :, 3] > alpha_thresh)
    if xs.size == 0:
        return pixmap
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return pixmap.copy(x0, y0, x1 - x0 + 1, y1 - y0 + 1)


def _add_padding(pixmap, padding_ratio=0.10):
    """给裁剪后的主体四周加内边距（默认 10%），避免圆形/异形主体被紧贴边缘裁切

    padding_ratio: 内边距 / 长边
    """
    w, h = pixmap.width(), pixmap.height()
    if w == 0 or h == 0:
        return pixmap
    pad = int(max(w, h) * padding_ratio)
    new_w, new_h = w + 2 * pad, h + 2 * pad
    canvas = QPixmap(new_w, new_h)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawPixmap(pad, pad, pixmap)
    painter.end()
    return canvas


def _remove_corner_background(pixmap, tolerance=30):
    """去除图片四角/边缘白色背景（Flood Fill 泛洪填充 + 边缘羽化 + 三重安全保护）

    专门处理「深色/浅色主体 + 白色圆角/白底」的 logo：
      1. 已有透明像素（alpha<255 占比 > 1%）→ 保留用户设计
      2. 检查四个角是否有白色 → 有则尝试去除（不再依赖四边中位数）
      3. Flood Fill 后若想删 > 60% 总面积 → 判定误删，放弃

    PySide6 兼容：使用 bytes() 读取 QImage 数据，避免 ptr.setsize() 崩溃。
    """
    w, h = pixmap.width(), pixmap.height()
    if w < 4 or h < 4:
        return pixmap

    # 快速通道：先用 QImage 看四个角。四角都不是白色（例如 logo.png 本身
    # 已经是透明圆角）时直接返回，不必为一个判断同步导入 numpy 并拷贝整图。
    probe = pixmap.toImage()
    corners_probe = (
        probe.pixelColor(0, 0), probe.pixelColor(w - 1, 0),
        probe.pixelColor(0, h - 1), probe.pixelColor(w - 1, h - 1),
    )
    if not any(c.red() >= 210 and c.green() >= 210 and c.blue() >= 210
               for c in corners_probe):
        return pixmap

    from collections import deque
    import numpy as np

    # 1. 读入 numpy 数组（PySide6 兼容方式）
    img = pixmap.toImage().convertToFormat(QImage.Format_RGBA8888)
    bpl = img.bytesPerLine()
    # PySide6: img.bits() 返回 memoryview，用 bytes() 拷贝为 bytes
    raw_bytes = bytes(img.bits())
    raw = np.frombuffer(raw_bytes, dtype=np.uint8).reshape(h, bpl)
    arr = raw[:, :w * 4].reshape(h, w, 4).copy()

    # 安全门 1：已有透明像素占比 > 15% → 判定为用户设计的透明背景，保留
    #    （抗锯齿边缘通常占 2-8%，15% 阈值可区分"白底+抗锯齿"与"透明底设计"）
    if np.count_nonzero(arr[:, :, 3] < 255) / (w * h) > 0.15:
        return pixmap

    # 安全门 2：检查四个角的颜色是否有"白色/接近白"
    #    只要求"任一角落"任一通道 >= 210 即可，兼容深色主体 + 白色圆角 logo
    corners = [
        arr[0, 0, :3], arr[0, -1, :3],
        arr[-1, 0, :3], arr[-1, -1, :3],
    ]
    has_white_corner = any(
        c[0] >= 210 and c[1] >= 210 and c[2] >= 210
        for c in corners
    )
    if not has_white_corner:
        return pixmap  # 四个角都没有白色，不需要处理

    # 2. 从「所有边缘像素」取白度 ≥ 210 的像素作为种子 + 收集背景参考色
    #    兼容情况 A：整张白底（四边都是白）→ 大量种子
    #    兼容情况 B：深色主体 + 白色圆角 → 只有角落的种子
    bg_candidates = []
    seed_positions = []
    for x in range(w):
        for y in (0, h - 1):
            r, g, b = int(arr[y, x, 0]), int(arr[y, x, 1]), int(arr[y, x, 2])
            if r >= 210 and g >= 210 and b >= 210:
                seed_positions.append((x, y))
                bg_candidates.append([r, g, b])
    for y in range(h):
        for x in (0, w - 1):
            r, g, b = int(arr[y, x, 0]), int(arr[y, x, 1]), int(arr[y, x, 2])
            if r >= 210 and g >= 210 and b >= 210:
                seed_positions.append((x, y))
                bg_candidates.append([r, g, b])

    if not bg_candidates:
        return pixmap

    # 背景色 = 所有白色种子像素的中位数（更鲁棒）
    bg_r, bg_g, bg_b = map(int, np.median(bg_candidates, axis=0))

    # 3. Flood Fill：从白色种子向内泛洪
    visited = np.zeros((h, w), dtype=np.uint8)
    q = deque(seed_positions)

    tol_sq = tolerance * tolerance * 3
    while q:
        x, y = q.popleft()
        if 0 <= x < w and 0 <= y < h and not visited[y, x]:
            r, g, b = arr[y, x, :3].astype(int)
            if (r - bg_r) ** 2 + (g - bg_g) ** 2 + (b - bg_b) ** 2 <= tol_sq:
                visited[y, x] = 1
                q.extend([(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)])

    # 安全门 3：想删的像素 > 60% → 判定误删，放弃
    if np.count_nonzero(visited) / (w * h) > 0.60:
        return pixmap

    # 4. 边缘羽化抗锯齿
    try:
        from scipy import ndimage as _ndi
        fg = (visited == 0).astype(np.uint8)
        dist = _ndi.distance_transform_edt(fg)
        edge_mask = dist < 1.5
        edge_alpha = np.clip(dist / 1.5, 0.0, 1.0) * 255
        alpha_new = np.where(edge_mask, edge_alpha, arr[:, :, 3].astype(float))
        alpha_new[visited == 1] = 0
        arr[:, :, 3] = np.clip(alpha_new, 0, 255).astype(np.uint8)
    except Exception:
        arr[visited == 1, 3] = 0

    # 5. 写回 QImage（PySide6 兼容：用处理后的 bytes 重建 QImage）
    processed_bytes = arr.tobytes()
    new_img = QImage(processed_bytes, w, h, bpl, QImage.Format_RGBA8888)
    # copy() 确保底层数据安全（QImage 不接管外部数据所有权）
    return QPixmap.fromImage(new_img.copy())


def _round_corners(pixmap, radius_ratio=0.20):
    """对 pixmap 做圆角裁剪（兜底），确保四角为绝对透明

    radius_ratio: 圆角半径 / 短边
    """
    w, h = pixmap.width(), pixmap.height()
    if w < 2 or h < 2:
        return pixmap
    r = int(min(w, h) * radius_ratio)
    if r <= 0:
        return pixmap

    canvas = QPixmap(w, h)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setBrush(QBrush(pixmap))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(0, 0, w, h, r, r)
    painter.end()
    return canvas


@lru_cache(maxsize=2)
def _build_logo_icon(include_padding):
    """按「带内边距 / 紧凑」两种形态各构建一次 QIcon（结果缓存复用）。

    QIcon 本身隐式共享；主程序、主窗口、托盘、设置面板拿到的是同一个图标，
    不必每次调用都把 1024px 原图重新缩放成 7 种尺寸。
    """
    pixmap = _load_logo_pixmap_raw()
    if pixmap is None:
        return None
    return _pixmap_to_icon(pixmap, include_padding=include_padding)


def load_logo_icon(size=64):
    """加载 Logo：优先使用 assets/logo.png，回退到代码生成

    为不同使用场景（任务栏、托盘、标题栏）预生成多尺寸 pixmap。
    关键处理：
      1. 去除四角背景色（适用于白底/纯色底图标）
      2. 在透明正方形画布上居中绘制，保证非正方形 logo 不出现白角
    """
    icon = _build_logo_icon(True)
    if icon is None:
        return generate_logo(size)
    return icon


def load_logo_icon_tight(size=64):
    """加载紧凑版 Logo：去除内部 padding，让主体填满容器

    用于标题栏徽标、设置面板侧栏等需要图标充满显示区域的场景。
    """
    icon = _build_logo_icon(False)
    if icon is None:
        return generate_logo(size)
    return icon


@lru_cache(maxsize=1)
def _load_logo_pixmap_raw():
    """从 assets/logo.png 读取原始 pixmap 并做背景清理"""
    logo_paths = [
        os.path.join(RES_DIR, 'assets', 'logo.png'),
        os.path.join(RES_DIR, 'assets', 'logo.jpg'),
        os.path.join(RES_DIR, 'logo.png'),
    ]
    for logo_path in logo_paths:
        if os.path.exists(logo_path):
            try:
                pixmap = QPixmap(logo_path)
                if not pixmap.isNull():
                    # 1. 去除白边背景
                    pixmap = _remove_corner_background(pixmap, tolerance=30)
                    # 2. 裁剪透明边缘
                    pixmap = _trim_transparent(pixmap, alpha_thresh=5)
                    return pixmap
            except Exception as e:
                print(f'[Logo] 加载 {logo_path} 失败: {e}')
    return None


def _pixmap_to_icon(pixmap, include_padding=True):
    """将处理后的 pixmap 转为 QIcon

    include_padding=True: 加 3% 内边距（适合任务栏/托盘）
    include_padding=False: 无内边距，主体填满（适合标题栏徽标）
    """
    if include_padding:
        pixmap = _add_padding(pixmap, padding_ratio=0.03)

    icon = QIcon()
    for s in [16, 24, 32, 48, 64, 128, 256]:
        canvas = QPixmap(s, s)
        canvas.fill(Qt.transparent)
        scaled = pixmap.scaled(
            s, s, Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation
        )
        sw, sh = scaled.width(), scaled.height()
        if sw > s or sh > s:
            cx = max(0, (sw - s) // 2)
            cy = max(0, (sh - s) // 2)
            scaled = scaled.copy(cx, cy, s, s)

        r = max(1, int(s * 0.08))
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setBrush(QBrush(scaled))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(0, 0, s, s, r, r)
        painter.end()
        icon.addPixmap(canvas)
    return icon
