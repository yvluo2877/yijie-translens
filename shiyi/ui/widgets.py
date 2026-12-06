"""可复用界面组件：统一外观，避免各页面重复写字体 + QSS。

所有组件都只依赖 `theme.py` 的令牌，改主题只需改一处。
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from shiyi.ui import theme as T


# ============================================================
# 文本
# ============================================================

class TitleLabel(QLabel):
    """页面 / 卡片标题。"""

    def __init__(self, text='', size=11, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(size, bold=True))
        self.setStyleSheet(T.text(T.INK))


class BodyLabel(QLabel):
    """正文 / 说明。"""

    def __init__(self, text='', size=9, color=None, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(size))
        self.setStyleSheet(T.text(color or T.INK_2))


class MutedLabel(QLabel):
    """次要说明文字（可换行）。"""

    def __init__(self, text='', size=8, color=None, wrap=True, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(size))
        self.setStyleSheet(T.text(color or T.INK_3))
        if wrap:
            self.setWordWrap(True)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)


class MonoLabel(QLabel):
    """等宽字体（数值、版本号、调试信息）。"""

    def __init__(self, text='', size=9, color=None, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(size, mono=True))
        self.setStyleSheet(T.text(color or T.INK_2, mono=True))


class SectionTitle(QWidget):
    """带蓝色竖条的分组标题。"""

    def __init__(self, text='', size=10, accent=None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        bar = QFrame()
        bar.setFixedSize(3, 14)
        bar.setStyleSheet(
            f'background: {accent or T.BLUE_600}; border-radius: 2px;')
        lay.addWidget(bar)

        self.label = TitleLabel(text, size)
        lay.addWidget(self.label)
        lay.addStretch(1)


class Badge(QLabel):
    """状态徽标（可用 / 缺失 / 计数）。"""

    def __init__(self, text='', color=None, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(8))
        self.set_color(color or T.BLUE_600)

    def set_color(self, color):
        self.setStyleSheet(T.badge_qss(color))


class KeyCap(QLabel):
    """快捷键键帽。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(9, bold=True, mono=True))
        self.setStyleSheet(T.keycap_qss())
        self.setAlignment(Qt.AlignCenter)


class ValuePill(QLabel):
    """滑块右侧的数值胶囊。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(9, bold=True, mono=True))
        self.setStyleSheet(T.value_pill_qss())
        self.setAlignment(Qt.AlignCenter)


# ============================================================
# 线条
# ============================================================

class Hairline(QFrame):
    """两端渐隐的分隔线。"""

    def __init__(self, color=None, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(T.hairline_qss(color or T.LINE))


class VLine(QFrame):
    """竖向发丝线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(1)
        self.setStyleSheet(f'background: {T.LINE}; border: none;')


class StatusDot(QLabel):
    """状态圆点。"""

    def __init__(self, color=None, size=8, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.set_color(color or T.INK_4, size)

    def set_color(self, color, size=8):
        self.setStyleSheet(
            f'background: {color}; border-radius: {size // 2}px;')


# ============================================================
# 容器
# ============================================================

class Card(QFrame):
    """亮色卡片容器。"""

    def __init__(self, name='settingCard', radius=T.R_LG, parent=None):
        super().__init__(parent)
        self._name = name
        self._radius = radius
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setStyleSheet(T.card_qss(name, radius))

    def set_selected(self, selected):
        self.setStyleSheet(T.card_qss(self._name, self._radius, selected))


class HudPanel(QFrame):
    """深空蓝 HUD 面板（叠在游戏画面上）。

    角标用 paintEvent 画，不占布局，也不会触发 QSS 重绘残影。
    """

    def __init__(self, name='hudPanel', radius=T.R_LG, soft=False,
                 ticks=True, parent=None):
        super().__init__(parent)
        self.setObjectName(name)
        self._ticks = ticks
        self.setStyleSheet(T.hud_panel_qss(name, radius, soft))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._ticks:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        T.draw_corner_ticks(p, self.rect(), QColor(56, 214, 255, 190),
                            length=12, inset=5, width=1.5)
        p.end()


# ============================================================
# 自绘：科幻感窗口底板（圆角 + 发丝线 + 四角角标）
# ============================================================

class HudFrame(QFrame):
    """亮色窗口底板：白→冰蓝渐变 + 1px 蓝边 + 四角角标。

    替代 QGraphicsDropShadowEffect —— 那个在 Windows 透明窗口下会留残影。
    """

    MARGIN = 24          # 外阴影留白
    RADIUS = 18
    BLUR = 40
    OFFSET_Y = 8

    def __init__(self, parent=None, ticks=True, grid=True):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._ticks = ticks
        self._grid = grid

    def content_rect(self):
        m = self.MARGIN
        return self.rect().adjusted(m, m, -m, -m)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 1. 清成全透明，避免系统背景与 QSS 合成残影
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QColor(0, 0, 0, 0))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        rect = self.content_rect()
        r = self.RADIUS

        # 2. 蓝色调柔和外阴影（多层叠加近似高斯模糊）
        for expand, alpha in ((self.BLUR, 10), (self.BLUR // 2, 16),
                              (self.BLUR // 3, 24), (self.BLUR // 5, 32),
                              (6, 24), (3, 18)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(26, 108, 240, alpha))
            p.drawRoundedRect(
                rect.adjusted(-expand, -expand + self.OFFSET_Y,
                              expand, expand + self.OFFSET_Y),
                r + expand * 0.6, r + expand * 0.6)

        # 3. 底板：白 → 极浅冰蓝
        from PySide6.QtGui import QLinearGradient
        lg = QLinearGradient(0, rect.top(), 0, rect.bottom())
        lg.setColorAt(0.0, QColor(255, 255, 255))
        lg.setColorAt(1.0, QColor(242, 247, 255))
        p.setBrush(lg)
        p.setPen(QPen(QColor(T.BLUE_200), 1))
        p.drawRoundedRect(rect, r, r)

        # 4. 顶部高光线（科幻感的克制表达）
        p.setPen(QPen(QColor(255, 255, 255, 220), 1))
        p.drawLine(rect.left() + r, rect.top() + 1,
                   rect.right() - r, rect.top() + 1)

        # 5. 四角角标
        if self._ticks:
            T.draw_corner_ticks(p, rect, QColor(T.BLUE_500), length=16,
                                inset=6, width=2)

        # 6. 极淡的网格点阵（只在底板内，密度很低，不抢内容）
        if self._grid:
            p.setPen(QPen(QColor(26, 108, 240, 16), 1))
            step = 22
            top, bottom = rect.top() + 14, rect.bottom() - 14
            left, right = rect.left() + 14, rect.right() - 14
            y = top
            while y < bottom:
                x = left
                while x < right:
                    p.drawPoint(x, y)
                    x += step
                y += step
        p.end()
