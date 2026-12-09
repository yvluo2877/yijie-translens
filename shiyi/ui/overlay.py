"""翻译覆盖层 - 文字自适应尺寸，位置稳定"""

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QWidget, QLabel

from shiyi.capture import make_click_through, exclude_from_capture
from shiyi.config import config
from shiyi.ui import theme as T

LABEL_MAX_W = 1600     # 单个翻译弹层最大宽度（覆盖原文区域）
LABEL_MIN_W = 60        # 最小宽度（避免中文两字竖排）
QSS_H_OVERHEAD = 22     # QSS padding-left+right (10+10) + border (2)


def _pad_x():
    return int(config.get('overlay_pad_x', 14))

def _pad_y():
    return int(config.get('overlay_pad_y', 12))

def _label_gap():
    return int(config.get('overlay_min_gap', 4))

def _pos_tolerance():
    return int(config.get('overlay_pos_tolerance', 30))

def _border_radius():
    return int(config.get('overlay_border_radius', 5))

def _opacity():
    """返回背景不透明度 alpha (0-255)"""
    v = int(config.get('overlay_opacity', 85))
    return max(30, min(255, int(255 * v / 100)))


def _make_label_stylesheet():
    """根据当前 config 生成 QLabel 样式（opacity/border-radius）"""
    a = _opacity()
    r = _border_radius()
    # 色值取自 theme（硬约束 #1：业务代码不出现字面色值）；
    # 背景与边框的 alpha 随「背景不透明度」滑块变化，所以用 theme 的 RGB 基元拼 rgba。
    return f'''
        QLabel {{
            color: {T.HUD_TEXT};
            background-color: rgba({T.HUD_BG_RGB}, {a});
            padding: 6px 10px;
            border-radius: {r}px;
            border: 1px solid rgba({T.HUD_LINE_RGB}, 120);
        }}
    '''
# QSS: padding:6px 10px + border:1px → 实际水平占用 10+10+1+1=22px
QSS_H_OVERHEAD = 22
# 最大横向偏移（防止标签被挤到屏幕另一侧）
MAX_X_OFFSET = 200


def _screen_dpr():
    """当前主屏的缩放比（150% → 1.5）

    截图/OCR 用的是物理像素，Qt 控件用的是逻辑像素，必须换算。
    """
    screen = QGuiApplication.primaryScreen()
    try:
        return float(screen.devicePixelRatio()) if screen else 1.0
    except Exception:
        return 1.0


class TranslationOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.labels = []
        self._old_labels = []
        self._visible = False
        self._stale_labels = {}  # id(label) → label, 待确认是否复用

        flags = Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def set_geometry(self, x, y, w, h):
        # 入参是物理像素（GetWindowRect / 截图坐标），换算成 Qt 逻辑像素
        dpr = _screen_dpr()
        if dpr and dpr != 1.0:
            x, y, w, h = x / dpr, y / dpr, w / dpr, h / dpr
        self.setGeometry(round(x), round(y), round(w), round(h))

    def set_fullscreen(self):
        screen = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(screen)

    def begin_batch(self, count):
        """新批次开始：将现有标签标记为待复用候选"""
        # 保存当前所有标签为"旧标签"，等待复用
        self._old_labels = self.labels[:]
        self._stale_labels = {id(lbl): lbl for lbl in self._old_labels}
        self.labels = []

    def finish_batch(self):
        """所有新结果到达后，清理未被复用的旧标签"""
        for lbl in self._stale_labels.values():
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self._stale_labels = {}
        self._old_labels = []

    def _find_matching_label(self, translated, x, y):
        """在旧标签中查找匹配：文本相同 + 位置接近"""
        tol = _pos_tolerance()
        for lid, lbl in self._stale_labels.items():
            if lbl.text() == translated:
                geo = lbl.geometry()
                lbl_cx = geo.x() + geo.width() // 2
                lbl_cy = geo.y() + geo.height() // 2
                if abs(lbl_cx - x) < tol and abs(lbl_cy - y) < tol:
                    return lid, lbl
        return None, None

    def _overlaps_existing(self, rect):
        """检查 rect 是否与已放置的标签重叠"""
        gap = _label_gap()
        for lbl in self.labels:
            existing = lbl.geometry()
            expanded = existing.adjusted(-gap, -gap, gap, gap)
            if rect.intersects(expanded):
                return True
        return False

    def _find_non_overlapping_pos(self, x, y, w, h):
        """如果当前位置与已有标签重叠，优先向下寻找空位（保持 x 不变）

        策略：
          1. 优先垂直偏移（保持 x 不变），最多向下偏移 100px
          2. 其次小幅横向偏移（±50px），避免标签漂移到屏幕另一侧
          3. 找不到空位时返回原位置（允许重叠，保证原文位置覆盖）
        """
        screen_h = self.height()
        screen_w = self.width()
        original_x = x

        # 1. 优先向下偏移（保持 x 不变），最多 100px
        for offset in range(0, min(100, screen_h - y - h), 5):
            test_rect = QRect(x, y + offset, w, h)
            if not self._overlaps_existing(test_rect):
                return x, y + offset

        # 2. 小幅横向偏移：先向右后向左，各最多 50px
        for offset in range(5, 51, 5):
            # 向右
            if x + offset + w <= screen_w - 4:
                test_rect = QRect(x + offset, y, w, h)
                if not self._overlaps_existing(test_rect):
                    return x + offset, y
            # 向左
            if x - offset >= 4:
                test_rect = QRect(x - offset, y, w, h)
                if not self._overlaps_existing(test_rect):
                    return x - offset, y

        # 3. 大幅向下偏移（最后手段）
        for offset in range(100, screen_h - y - h, 10):
            test_rect = QRect(x, y + offset, w, h)
            if not self._overlaps_existing(test_rect):
                return x, y + offset

        # 找不到空位，返回原位置（允许重叠，优先保证原文位置覆盖）
        return x, y

    def _compute_label_geometry(self, translated, bbox_w, bbox_h, x, y):
        """计算标签的最终几何信息 - 黑框覆盖原文区域，且翻译文本横向显示

        关键约束：
          1. 标签宽度必须足够容纳翻译文本在一行内显示（避免"搜\n索"竖排）
          2. 标签宽度至少覆盖原文区域宽度
          3. 标签高度至少覆盖原文区域高度
        """
        match_original = config.get('match_original_font', True)
        font_scale = int(config.get('font_scale', 72)) / 100.0  # 72% -> 0.72
        pad_x = _pad_x()
        pad_y = _pad_y()
        # 单行高度估算：限制最大单行高度为 30px，字号不超过 22pt
        est_single_h = min(bbox_h, 30)
        # 多行合并出来的段落，bbox 高度会是好几行，按单行字号会过大
        if bbox_h > 40 or len(str(translated)) > 40:
            est_single_h = min(est_single_h, 22)
        if match_original:
            font_size = max(9, min(24, int(est_single_h * 0.75 * font_scale / 0.72)))
        else:
            font_size = max(11, min(24, int(est_single_h * font_scale)))

        label = QLabel(str(translated))
        label.setFont(QFont('Microsoft YaHei', font_size, QFont.Bold))
        label.setStyleSheet(_make_label_stylesheet())
        label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        label.setWordWrap(True)

        fm = label.fontMetrics()
        # 翻译文本单行所需宽度
        text_w = fm.horizontalAdvance(str(translated))

        # 最小宽度：必须能容纳翻译文本一行 + QSS 水平开销
        # 短文本（标题/按钮）多留余量，避免最后一个字被挤到下一行
        short_text = len(str(translated)) <= 24
        min_text_w = text_w + QSS_H_OVERHEAD + (40 if short_text else 24)
        # 覆盖原文宽度：原文 bbox_w + 两侧 padding
        min_cover_w = bbox_w + pad_x * 2
        # 标签宽度 = max(文本需要宽度, 原文覆盖宽度)，限制在 [LABEL_MIN_W, 宽度上限]
        # 宽度上限跟随原文区域，避免长段落横跨整屏盖住旁边内容
        desired_w = max(min_text_w, min_cover_w, LABEL_MIN_W)
        width_cap = min(LABEL_MAX_W, max(int(bbox_w * 1.6) + pad_x * 2, 320))
        target_w = min(desired_w, width_cap)
        label.setFixedWidth(target_w)
        label.adjustSize()

        hint = label.sizeHint()
        final_w = target_w
        # 标签高度：至少覆盖原文区域高度 + 内边距 + 字号补偿
        height_compensation = int(font_size * 0.6) + 6
        min_cover_h = bbox_h + height_compensation + pad_y * 2 + 4
        final_h = max(hint.height(), min_cover_h)

        # boundingRect 双重校核：用真实可用宽度计算换行高度
        text_avail_w = max(final_w - QSS_H_OVERHEAD - 4, 20)
        fm_rect = fm.boundingRect(
            QRect(0, 0, text_avail_w, 999999),
            Qt.TextFlag.TextWordWrap | Qt.AlignLeft,
            str(translated)
        )
        calc_h = fm_rect.height() + pad_y * 2 + 4
        final_h = max(final_h, calc_h)

        # 防止超出屏幕右边缘：保持左边缘不动、压缩宽度换行，
        # 不要整体左移（否则长段落会横跨整个屏幕盖住无关内容）
        screen_w = self.width()
        max_avail = screen_w - x - 4
        if final_w > max_avail:
            if max_avail >= LABEL_MIN_W:
                final_w = max_avail
            else:
                x = max(4, screen_w - final_w - 4)

        screen_h = self.height()
        if y + final_h > screen_h - 4:
            final_h = screen_h - y - 4

        test_rect = QRect(x, y, final_w, final_h)
        if self._overlaps_existing(test_rect):
            x, y = self._find_non_overlapping_pos(x, y, final_w, final_h)

        label.deleteLater()
        return x, y, final_w, final_h, font_size

    def add_result(self, box, translated):
        if not translated:
            return

        ox = self.geometry().x()
        oy = self.geometry().y()
        dpr = _screen_dpr() or 1.0

        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        # 物理像素 → 覆盖层内逻辑坐标
        x = int(round(min(xs) / dpr - ox))
        y = int(round(min(ys) / dpr - oy))
        bbox_w = int(round((max(xs) - min(xs)) / dpr))
        bbox_h = int(round((max(ys) - min(ys)) / dpr))

        # 计算几何信息
        final_x, final_y, final_w, final_h, font_size = self._compute_label_geometry(
            translated, bbox_w, bbox_h, x, y
        )

        # 尝试复用旧标签（文本相同 + 位置接近）
        matched_id, matched_lbl = self._find_matching_label(translated, final_x, final_y)
        if matched_lbl is not None:
            # 复用旧标签：更新位置和大小
            del self._stale_labels[matched_id]
            old_font = matched_lbl.font()
            if abs(old_font.pointSize() - font_size) > 2:
                matched_lbl.setFont(QFont('Microsoft YaHei', font_size, QFont.Bold))
            # 刷新样式（不透明度/圆角可能变了）
            matched_lbl.setStyleSheet(_make_label_stylesheet())
            # 先更新宽度约束，再设置几何
            matched_lbl.setFixedWidth(final_w)
            matched_lbl.setGeometry(QRect(final_x - 2, final_y - 2, final_w, final_h))
            self.labels.append(matched_lbl)
            return

        # 新建标签
        label = QLabel(str(translated), self)
        label.setFont(QFont('Microsoft YaHei', font_size, QFont.Bold))
        label.setStyleSheet(_make_label_stylesheet())
        label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        label.setWordWrap(True)
        label.setFixedWidth(final_w)
        label.setGeometry(QRect(final_x - 2, final_y - 2, final_w, final_h))
        self.labels.append(label)
        label.show()

        if not self._visible:
            self.show()
            make_click_through(self)
            # 防止覆盖层被自己的截图流程再次识别
            exclude_from_capture(self)
            self._visible = True

    def hide_overlay(self):
        self.hide()
        self._visible = False
        for lbl in self.labels:
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self.labels = []
        for lbl in self._old_labels:
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self._old_labels = []
        self._stale_labels = {}
