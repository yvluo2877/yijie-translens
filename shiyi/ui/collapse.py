"""左侧折叠条：三角形箭头开关（译文汇总 / 病毒风险共用一套外观与交互）。

规则：
  · 收起：屏幕最左侧一条细长条（26×96），只画一个三角形箭头 ▶
  · 展开：同一位置的箭头翻成 ◀，面板在右侧展开，再点一次收起
  · 箭头窗口独立于面板窗口 —— 面板开着鼠标穿透（不挡 Steam）时箭头依然点得动，
    这也是不能把箭头做进面板里的原因（整窗穿透会把箭头一起废掉）。
"""

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from shiyi.capture import exclude_from_capture
from shiyi.config import config, save_config
from shiyi.ui import theme as T

STRIP_W = 52          # 细长条宽度（留出位置放小字标签，便于区分译文/风险）
STRIP_H = 96          # 细长条高度
BASE_RATIO = 0.32     # 第一条箭头距屏幕顶部的位置（按可用高度比例）
SLOT_GAP = 14         # 两条箭头之间的间距


class ArrowTab(QWidget):
    """细长条按钮：▶ 可展开 / ◀ 可收起，下方带一个小字标签说明这是哪个面板。"""

    clicked = Signal()

    def __init__(self, accent=T.BLUE_400, parent=None, label=''):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFixedSize(STRIP_W, STRIP_H)
        self.setCursor(Qt.PointingHandCursor)
        self._expanded = False
        self._hover = False
        self._attention = False
        self._accent = QColor(accent)
        self._label = str(label or '')
        self.hide()

    # ---------- 状态 ----------

    def set_expanded(self, on):
        on = bool(on)
        if on != self._expanded:
            self._expanded = on
            self.update()

    def set_attention(self, on):
        """收起状态下有新内容：箭头转琥珀色，提示「点我」。"""
        on = bool(on)
        if on != self._attention:
            self._attention = on
            self.update()

    # ---------- 交互 ----------

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    # ---------- 绘制 ----------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 9, 9)

        bg = QColor(16, 36, 66, 248) if self._hover else QColor(8, 20, 40, 244)
        p.fillPath(path, bg)

        border = QColor(self._accent)
        border.setAlpha(160 if self._hover else 90)
        p.setPen(QPen(border, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        color = QColor(T.HUD_WARN) if self._attention else QColor(self._accent)
        if self._hover:
            color = color.lighter(118)

        cx = self.width() / 2.0
        has_label = bool(self._label)
        # 带标签时箭头略微上移，把下方空间让给小字
        cy = self.height() * (0.36 if has_label else 0.5)
        half_h = 8.0
        half_w = 5.5
        tri = QPainterPath()
        if self._expanded:      # ◀ 收起
            tri.moveTo(cx - half_w, cy)
            tri.lineTo(cx + half_w, cy - half_h)
            tri.lineTo(cx + half_w, cy + half_h)
        else:                   # ▶ 展开
            tri.moveTo(cx + half_w, cy)
            tri.lineTo(cx - half_w, cy - half_h)
            tri.lineTo(cx - half_w, cy + half_h)
        tri.closeSubpath()
        p.setPen(Qt.NoPen)
        p.fillPath(tri, color)

        # 箭头下方的小字标签：一眼分清这是「译文」还是「风险」
        if has_label:
            p.setFont(T.font(8, bold=True))
            p.setPen(color)
            p.drawText(
                QRectF(0, cy + 13, self.width(), self.height() - cy - 13),
                Qt.AlignHCenter | Qt.AlignTop, self._label)
        p.end()


class CollapseHandle(QObject):
    """把面板与箭头绑在一起，并记住收起/展开状态（默认收起）。

    面板需要实现 on_collapse_changed(expanded)，负责自己显示/隐藏内容。
    """

    def __init__(self, panel, key, accent=T.BLUE_400, slot=0, label=''):
        super().__init__(panel)
        self.panel = panel
        self.key = key
        self.slot = slot
        self.tab = ArrowTab(accent, label=label)
        self.tab.clicked.connect(self.toggle)
        # 配置里存的是「是否收起」，缺省收起
        self._expanded = not bool(config.get(key, True))
        self.tab.set_expanded(self._expanded)

    # ---------- 状态 ----------

    def is_expanded(self):
        return self._expanded

    def is_collapsed(self):
        return not self._expanded

    # ---------- 箭头窗口 ----------

    def show_tab(self, attention=False):
        self._park()
        self.tab.set_expanded(self._expanded)
        self.tab.set_attention(bool(attention) and not self._expanded)
        self.tab.show()
        self.tab.raise_()
        exclude_from_capture(self.tab)

    def hide_tab(self):
        self.tab.hide()

    def toggle(self):
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded, save=True):
        expanded = bool(expanded)
        changed = expanded != self._expanded
        self._expanded = expanded
        self.tab.set_expanded(expanded)
        if expanded:
            self.tab.set_attention(False)
        if changed:
            self.panel.on_collapse_changed(expanded)
        self._park()
        if save:
            config[self.key] = not expanded
            save_config(config)

    def reposition(self):
        """面板挪动后让箭头跟上（面板可见时才需要）。"""
        if not self.tab.isHidden():
            self._park()

    def _park(self):
        """收起时贴屏幕左边缘（多条箭头纵向错开）；展开时贴到面板左上角。"""
        try:
            screen = QGuiApplication.primaryScreen().availableGeometry()
            if self._expanded and self.panel.isVisible():
                geo = self.panel.geometry()
                x = max(screen.x() + 2, geo.x() - STRIP_W - 6)
                y = geo.y() + 6
                y = max(screen.y() + 2,
                        min(y, screen.y() + screen.height() - STRIP_H - 10))
                self.tab.move(int(x), int(y))
                return
            y = screen.y() + int(screen.height() * BASE_RATIO)
            y += self.slot * (STRIP_H + SLOT_GAP)
            y = min(y, screen.y() + screen.height() - STRIP_H - 10)
            self.tab.move(screen.x() + 2, y)
        except Exception:
            pass
