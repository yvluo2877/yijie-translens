"""设置窗口 - 主页三模式 + 左导航设置面板"""

import os
from functools import lru_cache

from PySide6.QtCore import Qt, QTimer, QSize, QRect, QEvent, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import (QFont, QColor, QPainter, QPen, QBrush, QPixmap, QIcon,
                           QLinearGradient, QAction, QGuiApplication)
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QPushButton, QComboBox, QHBoxLayout,
    QSystemTrayIcon, QMenu, QFrame, QRadioButton, QButtonGroup,
    QMessageBox, QLineEdit, QDialog, QApplication,
    QGridLayout, QCheckBox, QSlider, QScrollArea, QSizePolicy,
    QListWidget
)

from shiyi.config import (config, save_config, DEFAULT_CONFIG, PRESETS, RES_DIR,
                          active_purpose)
from shiyi import api_stats
from shiyi.cache_policy import CacheJanitor, flush_on_exit
from shiyi.cache_policy import flush as flush_session_cache
from shiyi.cache_policy import is_ephemeral
from shiyi.i18n import tr
from shiyi.logo import load_logo_icon, load_logo_icon_tight
from shiyi.ui import theme as T
from shiyi.win_desktop import bring_widget_to_front
from shiyi.ui.widgets import (
    Badge, BodyLabel, Card, Hairline, HudFrame, KeyCap, MonoLabel, MutedLabel,
    SectionTitle, StatusDot, TitleLabel, ValuePill, VLine,
)


# 重型模块延迟到真正需要时再加载，避免拖慢主窗口出现。
@lru_cache(maxsize=1)
def _providers():
    # 只取元数据（名称 / 说明 / 是否需要密钥）；真正的翻译模块
    # （requests、线程池）等开始翻译时再导入。
    from shiyi.provider_meta import PROVIDER_META
    return PROVIDER_META


@lru_cache(maxsize=1)
def _dxgi_available():
    try:
        from shiyi.dxgi_capture import is_available
        return bool(is_available())
    except ImportError:
        return False


@lru_cache(maxsize=1)
def _cache_available():
    try:
        from shiyi.translate_cache import get_batch  # noqa: F401
        return True
    except ImportError:
        return False


@lru_cache(maxsize=1)
def _adv_ocr_available():
    try:
        from shiyi.ocr_advanced import multi_scale_ocr  # noqa: F401
        return True
    except ImportError:
        return False


def _shutdown_translate_pool():
    # 只有本次运行真的加载过翻译模块（requests / 线程池）才需要收尾；
    # 没开始过翻译时不要为了关线程池把重型模块现场导入一遍。
    import sys as _sys
    mod = _sys.modules.get('shiyi.translation')
    if mod is None:
        return
    try:
        mod.translate_pool.shutdown(wait=False)
    except Exception:
        pass


# ============================================================
# 对话框辅助：修复 WA_TranslucentBackground 主窗口弹出黑窗问题
# ============================================================
# 根因：主窗口设置了 WA_TranslucentBackground，弹窗继承后会被 DWM 当作
# 透明窗口渲染 → 黑块；原生 QInputDialog + QComboBox 弹层还会留下隐藏的
# 置顶辅助窗口。解决：强制清除透明属性 + 不透明样式；窗口选择改用自绘
# QListWidget 对话框，不再使用 QComboBox 弹层。

_DIALOG_QSS = T.dialog_qss()


def _center_dialog_on_parent(dlg, parent):
    """将对话框居中到父窗口屏幕位置"""
    if parent is None:
        return
    try:
        pw = parent.frameGeometry()
        cx = pw.center().x()
        cy = pw.center().y()
        cw = dlg.sizeHint()
        dlg.move(cx - cw.width() // 2, cy - cw.height() // 2)
    except Exception:
        pass


def _force_opaque_topmost(dlg):
    """强制对话框：独立顶层 + 不透明背景 + 显示前置

    根因 1：主窗口设置了 WA_TranslucentBackground，在 Windows DWM 下
    子窗口无法真正脱离透明渲染，必须让对话框成为独立顶层窗口。
    根因 2：主窗口设置了 WindowStaysOnTopHint，对话框必须同样设置
    该标志，否则会被主窗口遮挡而看不见，导致“弹窗失效 / 主窗口卡死”
    （ApplicationModal 阻塞了事件循环，但对话框被遮住无法操作）。
    必须在 show() / exec() 之前调用 setWindowFlags，避免运行中改
    flags 触发原生窗口重建导致闪烁或崩溃。
    注意：PySide6 中 QPalette 的枚举属性名变为小写（QPalette.Window →
    QPalette.window），直接用 setStyleSheet 设置背景即可，无需 QPalette。
    """
    # 关键：在 show() 之前设置 flags（包含置顶），避免运行中改 flags。
    # 不要再 OR Qt.Window：Dialog 与 Window 同时置位会让窗口类型变成非法组合，
    # Qt 为 QComboBox 弹窗创建的 SaveBits 辅助窗口关闭后仍带 WS_EX_TOPMOST。
    dlg.setWindowFlags(dlg.windowFlags() | Qt.Dialog | Qt.WindowStaysOnTopHint)
    dlg.setAttribute(Qt.WA_TranslucentBackground, False)
    dlg.setAttribute(Qt.WA_NoSystemBackground, False)
    dlg.setAutoFillBackground(True)
    # 不透明背景通过 QSS 控制，避免 PySide6/PyQt5 间 QPalette 枚举名差异
    dlg.setStyleSheet(_DIALOG_QSS)
    # 设为应用模态，阻塞主窗口直到对话框关闭
    dlg.setWindowModality(Qt.ApplicationModal)


def _has_configured_key():
    """是否已经填过任意一个「需要 Key」的引擎

    只要有一个可用，就不再推荐用户配置 Key（免得老用户被反复打扰）。
    """
    if str((config.get('ai') or {}).get('api_key') or '').strip():
        return True
    if str((config.get('deepl') or {}).get('api_key') or '').strip():
        return True
    for key in ('baidu', 'youdao'):
        d = config.get(key) or {}
        if str(d.get('appid') or '').strip() and str(d.get('secret') or '').strip():
            return True
    return False


def _provider_ready(key):
    """指定引擎当前是否可用：免费引擎永远可用，收费引擎要有 Key"""
    if key == 'ai':
        return bool(str((config.get('ai') or {}).get('api_key') or '').strip())
    if key == 'deepl':
        return bool(str((config.get('deepl') or {}).get('api_key') or '').strip())
    if key in ('baidu', 'youdao'):
        d = config.get(key) or {}
        return bool(str(d.get('appid') or '').strip() and str(d.get('secret') or '').strip())
    return True


def _show_message_box(parent, icon, title, text, buttons=QMessageBox.Ok, default=QMessageBox.Ok):
    """包装 QMessageBox：独立顶层窗口 + 置顶 + 不透明背景

    注意：PySide6 中 QMessageBox(icon, title, text, buttons, parent) 这种
    5 位置参数的 PyQt5 写法已不再支持 —— icon/title/text 之后有 `/`
    位置参数分隔符，buttons 与 parent 必须用关键字传。
    为避免版本差异引发 TypeError（弹窗静默失败），统一改用 setter。

    关键：parent 必须传入（不能为 None），否则在 Windows DWM 下与
    透明无边框主窗口的 z-order 不可控，对话框可能被遮挡。
    """
    msg = QMessageBox(parent=parent)
    msg.setIcon(icon)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setStandardButtons(buttons)
    msg.setDefaultButton(default)
    _force_opaque_topmost(msg)
    _center_dialog_on_parent(msg, parent)
    try:
        return msg.exec()
    finally:
        msg.deleteLater()


class WindowPickerDialog(QDialog):
    """自绘窗口选择对话框：不用 QComboBox 弹窗，避免黑块与隐藏置顶辅助窗口。

    列表项带序号，重名窗口也能精确映射到对应 HWND；取消 / Esc /
    右上角关闭都走 QDialog.reject()，不留下任何后台顶层窗口。
    """

    def __init__(self, parent, windows):
        super().__init__(parent)
        self._windows = list(windows)
        self.setWindowTitle(tr('选择应用窗口'))
        self.setObjectName('windowPickerDialog')
        _force_opaque_topmost(self)
        self.setWindowFlag(Qt.WindowCloseButtonHint, True)
        self.resize(430, 380)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        tip = QLabel(tr('请选择要翻译的窗口：'))
        tip.setFont(T.font(10))
        lay.addWidget(tip)

        self.list_widget = QListWidget()
        self.list_widget.setFont(T.font(9))
        # 序号保证同标题窗口的显示项唯一；真实映射走 currentRow，不靠标题反查
        for idx, (_hwnd, title) in enumerate(self._windows):
            self.list_widget.addItem(f'{idx + 1:02d}. {title}')
        if self._windows:
            self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self.accept())
        lay.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton(tr('取消'))
        btn_cancel.setFont(T.font(9))
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton(tr('确定'))
        btn_ok.setFont(T.font(9))
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)

        _center_dialog_on_parent(self, parent)

    def selected_index(self):
        return self.list_widget.currentRow()

    def exec(self):
        try:
            return super().exec()
        finally:
            self.close()
            self.deleteLater()


# 翻译线程在首次启动翻译时再导入，避免启动时加载 OCR / ONNX Runtime。
from shiyi.ui.overlay import TranslationOverlay
from shiyi.ui.reading_page import TranslationPage
from shiyi.ui.floating_ball import FloatingBall
from shiyi.ui.region_selector import RegionSelector
from shiyi.ui.risk_panel import RiskPanel


# ============================================================
# 品牌配置
# ============================================================

_PROVIDER_COLORS = {
    'ai':           '#10A37F',
    'baidu':       '#2932E1',
    'youdao':      '#E8380D',
    'deepl':       '#0F2B46',
    'google_free': '#4285F4',
    'mymemory':    '#7B1FA2',
}
_PROVIDER_SHORT = {
    'ai':           'AI',
    'baidu':       'du',
    'youdao':      'yd',
    'deepl':       'D',
    'google_free': 'G',
    'mymemory':    'M',
}


# ============================================================
# 窗口底板：圆角 + 发丝线 + 科幻角标（见 widgets.HudFrame）
# ============================================================


def _load_provider_icon(provider_key, size=40):
    """优先从 assets/providers/ 加载图标，回退到代码绘制

    支持的图标格式：.png / .jpg / .jpeg / .ico / .svg
    命名规则：{provider_key}.png，如 baidu.png, deepl.png, ai.png
    """
    providers_dir = os.path.join(RES_DIR, 'assets', 'providers')
    for ext in ('.png', '.jpg', '.jpeg', '.ico'):
        p = os.path.join(providers_dir, f'{provider_key}{ext}')
        if os.path.exists(p):
            pm = QPixmap(p)
            if not pm.isNull():
                return QIcon(pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    # 回退：代码绘制彩色圆形 + 缩写
    color = QColor(_PROVIDER_COLORS.get(provider_key, T.BLUE_600))
    text = _PROVIDER_SHORT.get(provider_key, '?')
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QBrush(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.setPen(QPen(QColor('white')))
    font = QFont('Arial', max(10, int(size * 0.4)), QFont.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignCenter, text)
    p.end()
    return QIcon(pix)


def _make_mode_icon(mode, size=56, color=T.BLUE_600):
    """绘制三模式图标，color 控制图标主色"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)

    c = QColor(color)
    pen = QPen(c, max(2, int(size * 0.05)))
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    m = int(size * 0.22)
    iw = size - 2 * m

    if mode == 'fullscreen':
        h = int(iw * 0.6)
        p.drawRoundedRect(m, m, iw, h, 3, 3)
        # 底部两个小支架
        p.setBrush(QBrush(c))
        leg_w = max(2, int(size * 0.06))
        leg_h = max(2, int(size * 0.05))
        cx = m + iw // 2
        p.drawRect(cx - leg_w - 1, m + h + 1, leg_w, leg_h)
        p.drawRect(cx + 1, m + h + 1, leg_w, leg_h)
    elif mode == 'window':
        p.drawRoundedRect(m, m, iw, iw, 3, 3)
        p.setBrush(QBrush(c))
        p.drawRect(m, m, iw, max(3, int(size * 0.1)))
    else:
        dash = QPen(c, max(1.5, size * 0.035), Qt.DashLine)
        p.setPen(dash)
        p.drawRect(m, m, iw, iw)
        p.setPen(pen)
        c2 = max(3, int(size * 0.06))
        lines = [
            (m, m, m + c2, m), (m, m, m, m + c2),
            (m + iw, m, m + iw - c2, m), (m + iw, m, m + iw, m + c2),
            (m, m + iw, m + c2, m + iw), (m, m + iw, m, m + iw - c2),
            (m + iw, m + iw, m + iw - c2, m + iw), (m + iw, m + iw, m + iw, m + iw - c2),
        ]
        for x1, y1, x2, y2 in lines:
            p.drawLine(x1, y1, x2, y2)
    p.end()
    return QIcon(pix)


def _make_gear_icon(size=20):
    """绘制简洁齿轮图标"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    cx, cy = size / 2, size / 2
    outer_r = size * 0.42
    inner_r = size * 0.22
    pen = QPen(QColor(T.INK_3), max(1.5, size * 0.08))
    p.setPen(pen)
    p.drawEllipse(int(cx - outer_r), int(cy - outer_r), int(outer_r * 2), int(outer_r * 2))
    p.drawEllipse(int(cx - inner_r), int(cy - inner_r), int(inner_r * 2), int(inner_r * 2))
    for i, (dx, dy) in enumerate([
        (outer_r - 1, -2), (outer_r - 1, 2),
        (-2, outer_r - 1), (2, outer_r - 1),
        (-outer_r + 1, -2), (-outer_r + 1, 2),
        (-2, -outer_r + 1), (2, -outer_r + 1),
    ]):
        x1 = int(cx + dx)
        y1 = int(cy + dy)
        if i % 2 == 0:
            x2 = x1 + 3 if dx > 0 else x1 - 3 if dx < 0 else x1
            y2 = y1
        else:
            x2 = x1
            y2 = y1 + 3 if dy > 0 else y1 - 3 if dy < 0 else y1
        p.drawLine(x1, y1, x2, y2)
    p.end()
    return QIcon(pix)


def _make_power_icon(size=16, color=T.INK_3):
    """绘制电源符号（开口圆环 + 顶部竖线），用于「退出」按钮。"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), max(1.5, size * 0.11))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    r = size * 0.36
    cx = size / 2.0
    cy = size / 2.0 + size * 0.06
    rect = QRect(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
    # Qt 角度单位是 1/16 度，0 度在 3 点钟方向；从 120° 顺时针扫 300°，顶部留缺口
    p.drawArc(rect, 120 * 16, -300 * 16)
    # 竖线穿过缺口
    p.drawLine(int(cx), int(cy - r * 1.45), int(cx), int(cy - r * 0.1))
    p.end()
    return QIcon(pix)


def _draw_nav_icon(icon_type, size=22, color=T.INK_3):
    """绘制左侧导航图标，color 控制图标主色"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = QColor(color)
    pen = QPen(c, 2)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if icon_type == 'general':
        # 常规：三条调节线
        for i, y in enumerate((6, 11, 16)):
            p.drawLine(3, y, 19, y)
            knob_x = (7, 15, 10)[i]
            p.setBrush(QBrush(c))
            p.setPen(Qt.NoPen)
            p.drawEllipse(knob_x - 2, y - 2, 4, 4)
            p.setBrush(Qt.NoBrush)
            p.setPen(pen)
    elif icon_type == 'developer':
        # 开发者：代码尖括号
        p.drawLine(8, 6, 3, 11)
        p.drawLine(3, 11, 8, 16)
        p.drawLine(14, 6, 19, 11)
        p.drawLine(19, 11, 14, 16)
        p.drawLine(12, 5, 10, 17)
    elif icon_type == 'provider':
        # 翻译源：语言翻译图标
        p.drawRoundedRect(1, 2, 14, 11, 2, 2)
        p.setBrush(QBrush(c))
        p.setPen(Qt.NoPen)
        p.drawRect(4, 5, 2, 5)
        p.drawRect(10, 7, 2, 5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 2))
        # 箭头
        p.drawLine(14, 4, 18, 4)
        p.drawLine(16, 2, 18, 4)
        p.drawLine(16, 6, 18, 4)
    elif icon_type == 'perf':
        # 性能：仪表盘
        cx, cy = size / 2, size - 4
        r = 7
        p.drawArc(int(cx - r), int(cy - r - 2), int(r * 2), int(r * 2), 200 * 16, 140 * 16)
        p.setBrush(QBrush(c))
        p.setPen(Qt.NoPen)
        p.drawEllipse(int(cx - 1.5), int(cy - r - 4), 3, 3)
    elif icon_type == 'ui':
        # 界面：窗口
        light_c = QColor(color)
        light_c.setAlpha(60)
        p.setBrush(QBrush(light_c))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, 18, 16, 3, 3)
        p.setBrush(QBrush(c))
        p.drawEllipse(4, 5, 2, 2)
        p.drawEllipse(7, 5, 2, 2)
        p.drawEllipse(10, 5, 2, 2)
        p.setBrush(Qt.NoBrush)
        sep_c = QColor(color)
        sep_c.setAlpha(80)
        p.setPen(QPen(sep_c, 1))
        p.drawLine(2, 9, 20, 9)

    p.end()
    return QIcon(pix)


# ============================================================
# 模式卡片
# ============================================================

class ModeCard(QFrame):
    clicked = Signal(str)

    def __init__(self, mode_key, title, desc, parent=None):
        super().__init__(parent)
        self.mode_key = mode_key
        self._selected = False
        self.setObjectName(f'modeCard_{mode_key}')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(132)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)

        # 顶部图标舱（选中变实心蓝）
        self.icon_wrap = QFrame()
        self.icon_wrap.setObjectName(f'iconWrap_{mode_key}')
        self.icon_wrap.setFixedSize(60, 60)
        icon_wrap_lay = QVBoxLayout(self.icon_wrap)
        icon_wrap_lay.setContentsMargins(0, 0, 0, 0)
        icon_wrap_lay.setAlignment(Qt.AlignCenter)
        self._icon_white = _make_mode_icon(mode_key, 48, color=T.WHITE)
        self._icon_blue = _make_mode_icon(mode_key, 48, color=T.BLUE_600)
        self.icon_label = QLabel()
        self.icon_label.setAlignment(Qt.AlignCenter)
        icon_wrap_lay.addWidget(self.icon_label)
        layout.addWidget(self.icon_wrap, 0, Qt.AlignCenter)

        title_l = TitleLabel(title, 11)
        title_l.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_l)

        desc_l = MutedLabel(desc, 8, wrap=False)
        desc_l.setAlignment(Qt.AlignCenter)
        layout.addWidget(desc_l)

        self._update_style()

    def set_selected(self, selected):
        self._selected = selected
        self._update_style()

    def _update_style(self):
        key = self.mode_key
        obj = self.objectName()
        if self._selected:
            self.setStyleSheet(f'''
                ModeCard#{obj} {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {T.WHITE}, stop:1 {T.BLUE_050});
                    border: 1.5px solid {T.BLUE_600};
                    border-radius: {T.R_LG}px;
                }}
                ModeCard#{obj} > QLabel {{ background: transparent; color: {T.INK}; }}
                ModeCard#{obj} QFrame#iconWrap_{key} {{
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                        stop:0 {T.BLUE_700}, stop:1 {T.BLUE_500});
                    border-radius: 16px;
                }}
                ModeCard#{obj} QFrame#iconWrap_{key} QLabel {{ background: transparent; }}
            ''')
            self.icon_label.setPixmap(self._icon_white.pixmap(48, 48))
        else:
            self.setStyleSheet(f'''
                ModeCard#{obj} {{
                    background: {T.WHITE};
                    border: 1px solid {T.LINE};
                    border-radius: {T.R_LG}px;
                }}
                ModeCard#{obj}:hover {{
                    background: {T.BLUE_050};
                    border: 1px solid {T.BLUE_300};
                }}
                ModeCard#{obj} > QLabel {{ background: transparent; color: {T.INK}; }}
                ModeCard#{obj} QFrame#iconWrap_{key} {{
                    background: {T.SURFACE_2};
                    border-radius: 16px;
                }}
                ModeCard#{obj} QFrame#iconWrap_{key} QLabel {{ background: transparent; }}
            ''')
            self.icon_label.setPixmap(self._icon_blue.pixmap(48, 48))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.mode_key)
            event.accept()
        super().mousePressEvent(event)


# ============================================================
# 设置面板（左导航）
# ============================================================

class NavButton(QFrame):
    clicked = Signal()

    def __init__(self, icon_type, text, index='', parent=None):
        super().__init__(parent)
        self._selected = False
        self._icon_type = icon_type
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(0)

        # 选中态左边条
        self.indicator = QFrame()
        self.indicator.setFixedWidth(3)
        self.indicator.setStyleSheet(
            f'background: {T.BLUE_600}; border-radius: 2px;')
        self.indicator.hide()
        lay.addWidget(self.indicator)

        inner = QHBoxLayout()
        inner.setContentsMargins(10, 4, 10, 4)
        inner.setSpacing(10)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(22, 22)
        self._icon_gray = _draw_nav_icon(icon_type, 22, color=T.INK_3)
        self._icon_blue = _draw_nav_icon(icon_type, 22, color=T.BLUE_600)
        self.icon_lbl.setPixmap(self._icon_gray.pixmap(22, 22))
        inner.addWidget(self.icon_lbl)

        self.text_lbl = QLabel(text)
        inner.addWidget(self.text_lbl)

        inner.addStretch()

        # 序号：等宽小字，科幻感来自这种「编号」细节
        self.index_lbl = MonoLabel(index, 8, color=T.INK_4)
        inner.addWidget(self.index_lbl)

        lay.addLayout(inner, 1)

        self._update_style()

    def set_selected(self, selected):
        self._selected = selected
        self._update_style()

    def _update_style(self):
        if self._selected:
            self.indicator.show()
            self.setStyleSheet(f'''
                NavButton {{
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                        stop:0 {T.BLUE_100}, stop:1 {T.BLUE_050});
                    border: none;
                    border-radius: {T.R_MD}px;
                }}
                NavButton > QLabel {{ background: transparent; color: {T.BLUE_700}; }}
            ''')
            self.text_lbl.setFont(T.font(10, bold=True))
            self.index_lbl.setStyleSheet(T.text(T.BLUE_500, mono=True))
            self.icon_lbl.setPixmap(self._icon_blue.pixmap(22, 22))
        else:
            self.indicator.hide()
            self.setStyleSheet(f'''
                NavButton {{
                    background: transparent;
                    border: none;
                    border-radius: {T.R_MD}px;
                }}
                NavButton:hover {{ background: {T.SURFACE_2}; }}
                NavButton > QLabel {{ background: transparent; color: {T.INK_2}; }}
            ''')
            self.text_lbl.setFont(T.font(10))
            self.index_lbl.setStyleSheet(T.text(T.INK_4, mono=True))
            self.icon_lbl.setPixmap(self._icon_gray.pixmap(22, 22))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        super().mousePressEvent(event)


class SettingsPanel(QFrame):
    def __init__(self, parent=None, on_back=None, logo_icon=None,
                 reading_page=None, on_reading_passthrough=None,
                 on_reading_opaque=None):
        super().__init__(parent)
        self._on_back_callback = on_back
        self._logo_icon = logo_icon
        # 界面页要读写译文页状态，页面本身不持有它，统一由主窗口注入
        self._reading_page = reading_page
        self._on_reading_passthrough = on_reading_passthrough
        self._on_reading_opaque = on_reading_opaque
        self.setObjectName('settingsPanel')
        # 与主窗口同样的无残影配置：避免 Windows 下透明窗口背景与 QSS 渐变合成残影
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.setStyleSheet(
            'QFrame#settingsPanel QLabel { background: transparent; }'
            + T.combo_qss()
            + T.input_qss()
            + T.checkbox_qss()
            + T.radio_qss()
            + T.slider_qss()
            + f'''
            QFrame#settingsPanel QPushButton#cardBtn {{
                background: {T.WHITE}; border: 1px solid {T.LINE};
                border-radius: {T.R_LG}px; padding: 14px 16px;
            }}
            QFrame#settingsPanel QPushButton#cardBtn:hover {{
                border-color: {T.BLUE_300}; background: {T.BLUE_050};
            }}
            '''
        )

        self._provider_btns = {}
        self._nav_buttons = {}
        self._fit_generation = 0
        self._current_tab = 'general'
        self.current_provider = config.get('translation_source', 'baidu')

        self._build_ui()
        self._refresh_provider_ui(self.current_provider)
        self._rebuild_api_form(self.current_provider)

    def paintEvent(self, event):
        """SettingsPanel 的 paintEvent：清透明 + 手动绘制圆角底板。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        lg = QLinearGradient(0, 0, 0, self.height())
        lg.setColorAt(0.0, QColor(255, 255, 255))
        lg.setColorAt(1.0, QColor(242, 247, 255))
        p.setBrush(QBrush(lg))
        p.setPen(QPen(QColor(T.BLUE_200), 1))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1),
                          HudFrame.RADIUS, HudFrame.RADIUS)
        p.end()

    def _build_ui(self):
        main_hbox = QHBoxLayout(self)
        main_hbox.setContentsMargins(0, 0, 0, 0)
        main_hbox.setSpacing(0)

        # ============== 左侧导航 ==============
        nav_frame = QFrame()
        nav_frame.setObjectName('navFrame')
        nav_frame.setFixedWidth(168)
        nav_frame.setStyleSheet(f'''
            QFrame#navFrame {{
                background: {T.WHITE};
                border-radius: {HudFrame.RADIUS}px 0 0 {HudFrame.RADIUS}px;
                border: none;
            }}
        ''')
        nav_lay = QVBoxLayout(nav_frame)
        nav_lay.setContentsMargins(14, 18, 14, 18)
        nav_lay.setSpacing(6)

        # 返回按钮
        back_btn = QPushButton(tr('← 返回'))
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setFont(T.font(9))
        back_btn.setStyleSheet(T.btn_ghost(pad='4px 8px'))
        back_btn.clicked.connect(lambda: self._on_back_callback() if self._on_back_callback else self.hide())
        nav_lay.addWidget(back_btn)

        nav_lay.addSpacing(8)

        # 品牌行
        nav_brand_row = QHBoxLayout()
        nav_brand_row.setContentsMargins(4, 0, 4, 0)
        nav_brand_row.setSpacing(8)
        nav_logo_lbl = QLabel()
        nav_logo_lbl.setPixmap(self._logo_icon.pixmap(30, 30))
        nav_logo_lbl.setAlignment(Qt.AlignCenter)
        nav_logo_lbl.setStyleSheet('background: transparent;')
        nav_brand_row.addWidget(nav_logo_lbl)
        nl_txt = TitleLabel(tr('译界'), 12)
        nav_brand_row.addWidget(nl_txt)
        nav_brand_row.addStretch()
        nav_lay.addLayout(nav_brand_row)

        nav_lay.addSpacing(6)
        nav_lay.addWidget(Hairline())
        nav_lay.addSpacing(6)

        # 导航项
        nav_items = [
            ('general', tr('常规'), '01'), ('provider', tr('翻译源'), '02'),
            ('perf', tr('性能'), '03'), ('ui', tr('界面'), '04'),
            ('developer', tr('开发者'), '05'),
        ]
        for key, text, idx in nav_items:
            btn = NavButton(key, text, idx)
            btn.clicked.connect(lambda k=key: self._switch_tab(k))
            self._nav_buttons[key] = btn
            nav_lay.addWidget(btn)

        nav_lay.addStretch()

        # 初始化按钮
        reset_btn = QPushButton(tr('初始化'))
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setFont(T.font(9))
        reset_btn.setStyleSheet(T.btn_danger(pad='6px 10px'))
        reset_btn.clicked.connect(self._on_reset_defaults)
        nav_lay.addWidget(reset_btn)

        main_hbox.addWidget(nav_frame)
        main_hbox.addWidget(VLine())

        # ============== 右侧内容区（滚动） ==============
        scroll = QScrollArea()
        scroll.setObjectName('settingsScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(T.scrollbar_qss())
        self._settings_scroll = scroll

        content_frame = QFrame()
        content_frame.setStyleSheet('background: transparent;')
        content_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        content_lay = QVBoxLayout(content_frame)
        content_lay.setContentsMargins(22, 20, 22, 20)
        content_lay.setSpacing(14)

        # 标题栏
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.setContentsMargins(0, 0, 0, 0)

        title_row.addWidget(SectionTitle('', 15))
        self._title_widget = title_row.itemAt(0).widget()
        self.tab_title = self._title_widget.label
        title_row.addStretch()
        content_lay.addLayout(title_row)
        content_lay.addWidget(Hairline())

        # 动态内容堆叠
        self.content_container = QVBoxLayout()
        self.content_container.setSpacing(12)
        content_lay.addLayout(self.content_container, 1)

        scroll.setWidget(content_frame)
        main_hbox.addWidget(scroll, 1)

        # 初始化导航选中
        self._switch_tab('general')

    # ============== 导航切换 ==============

    def _switch_tab(self, tab_key):
        self._current_tab = tab_key
        for k, btn in self._nav_buttons.items():
            btn.set_selected(k == tab_key)
        # 清空内容
        while self.content_container.count():
            item = self.content_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif item.layout():
                while item.layout().count():
                    s = item.layout().takeAt(0)
                    sw = s.widget()
                    if sw is not None:
                        sw.setParent(None)
                        sw.deleteLater()

        if tab_key == 'general':
            self.tab_title.setText(tr('常规'))
            self._build_general_tab()
        elif tab_key == 'provider':
            self.tab_title.setText(tr('翻译源'))
            self._build_provider_tab()
        elif tab_key == 'perf':
            self.tab_title.setText(tr('性能'))
            self._build_perf_tab()
        elif tab_key == 'developer':
            self.tab_title.setText(tr('开发者'))
            self._build_developer_tab()
        else:
            self.tab_title.setText(tr('界面'))
            self._build_ui_tab()
        self._fit_content()
        self._install_settings_wheel_filter()

    def _install_settings_wheel_filter(self):
        """把内容区所有控件的滚轮交给右侧 QScrollArea。

        滑块 / 下拉框默认会吃掉滚轮（改自己的值），用户会觉得右侧“滚不动”。
        安装到每个子控件而不是父容器：Qt 事件过滤器只观察直接挂靠的对象。
        """
        scroll = getattr(self, '_settings_scroll', None)
        if scroll is None:
            return
        frame = self.content_container.parentWidget()
        if frame is None:
            return
        for widget in [frame] + frame.findChildren(QWidget):
            if widget is scroll.viewport():
                continue
            try:
                widget.removeEventFilter(self)
                widget.installEventFilter(self)
            except Exception:
                pass

    def eventFilter(self, obj, event):
        # Ctrl+滚轮留给滑块做精细调节；普通滚轮统一滚动右侧内容
        if (event.type() == QEvent.Wheel
                and not (event.modifiers() & Qt.ControlModifier)
                and getattr(self, '_settings_scroll', None) is not None):
            scroll = self._settings_scroll
            frame = self.content_container.parentWidget()
            in_content = (obj is frame or (frame is not None and frame.isAncestorOf(obj)))
            if in_content and obj is not scroll.viewport():
                QApplication.sendEvent(scroll.viewport(), event)
                return True
        return super().eventFilter(obj, event)

    def _fit_content(self):
        """把滚动内容区的最小高度顶到 sizeHint。

        QScrollArea(widgetResizable=True) 只保证内容不小于 minimumSizeHint，
        而可换行标签的 minimumSizeHint 高度接近 0 —— 内容一多整页会被压扁
        （卡片被挤成一条、文字高度变 0）。这里显式钉住高度即可。

        旧实现用 _fit_pending 丢弃重入：连续切页签 / 缩放时新页签会沿用上一页
        的高度，导致内容被裁剪、滚动条消失。改为带代号的延迟重算，后一次
        请求一定覆盖前一次。
        """
        self._fit_generation = getattr(self, '_fit_generation', 0) + 1
        generation = self._fit_generation
        # 面板还没显示时不做整页布局激活：启动阶段面板是隐藏的，
        # 此时对整棵控件树反复 activate() 要花几百毫秒却没人看得到。
        # 记下代号，等第一次 showEvent 再统一对齐高度。
        if not self.isVisible():
            return
        self._do_fit()
        QTimer.singleShot(0, lambda: self._do_fit_deferred(generation))

    def _do_fit(self):
        frame = self.content_container.parentWidget()
        if frame is None:
            return
        lay = frame.layout()
        # 滚动条出现后 viewport 变窄，换行高度可能再变；迭代到高度稳定。
        for _ in range(4):
            old = frame.minimumHeight()
            frame.setMinimumHeight(0)
            if lay is not None:
                lay.invalidate()
                lay.activate()
            hint = frame.sizeHint().height()
            frame.setMinimumHeight(hint)
            if hint == old and frame.height() == hint:
                break

    def _do_fit_deferred(self, generation):
        if generation == getattr(self, '_fit_generation', 0):
            self._do_fit()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_content()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_content()

    # ============== 常规页 ==============

    _PRESET_INFO = {
        'fast': {
            'name': '性能',
            'desc': '最快翻译速度，降低 OCR 分辨率与检测灵敏度',
            'detail': 'OCR↓ · 阈值↑ · 间隔↓',
            'color': T.OK,
            'bg': T.OK_BG,
        },
        'balanced': {
            'name': '综合',
            'desc': '速度与准确度平衡，适合大多数场景',
            'detail': '中等分辨率 · 标准阈值',
            'color': T.BLUE_600,
            'bg': T.BLUE_050,
        },
        'accurate': {
            'name': '精细',
            'desc': '最高准确度，高分辨率 OCR，严格检测',
            'detail': 'OCR↑ · 阈值↓ · 多帧确认↑',
            'color': T.WARN,
            'bg': T.WARN_BG,
        },
    }

    def _build_general_tab(self):
        c = self.content_container

        c.addWidget(MutedLabel(
            tr('选择预设方案，一键应用对应的性能与翻译参数'), 9))

        current_preset = config.get('preset', 'balanced')
        self._preset_radios = {}
        self._preset_cards = {}
        self._preset_group = QButtonGroup(self)
        self._preset_group.setExclusive(True)

        for key in ['fast', 'balanced', 'accurate']:
            info = self._PRESET_INFO[key]
            is_selected = current_preset == key

            card = Card(f'preset_card_{key}')
            card.setFixedHeight(76)
            card.setCursor(Qt.PointingHandCursor)

            card_lay = QHBoxLayout(card)
            card_lay.setContentsMargins(0, 0, 0, 0)
            card_lay.setSpacing(0)

            # 彩色左边条
            strip = QFrame()
            strip.setFixedWidth(4)
            strip.setStyleSheet(
                f'background: {info["color"]}; border-radius: 2px;')
            card_lay.addWidget(strip)

            content = QHBoxLayout()
            content.setContentsMargins(16, 10, 16, 10)
            content.setSpacing(10)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(3)

            head = QHBoxLayout()
            head.setSpacing(8)
            head.addWidget(TitleLabel(tr(info['name']), 11))
            detail = MonoLabel(tr(info['detail']), 8, color=T.INK_4)
            head.addWidget(detail)
            head.addStretch()
            txt_col.addLayout(head)

            d_lbl = MutedLabel(tr(info['desc']), 8)
            txt_col.addWidget(d_lbl)

            content.addLayout(txt_col, 1)

            # 打勾选择框（QCheckBox + QButtonGroup 实现互斥）
            cb = QCheckBox()
            cb.setChecked(is_selected)
            cb.setCursor(Qt.PointingHandCursor)
            cb.setStyleSheet(T.checkbox_qss(info['color'], box=22, radius=6))
            self._preset_group.addButton(cb)
            self._preset_radios[key] = cb
            content.addWidget(cb)

            card_lay.addLayout(content, 1)

            self._preset_cards[key] = card
            self._update_preset_card_style(key)

            # 点击卡片任意位置都可选择
            card.mousePressEvent = lambda e, k=key: self._select_preset(k)
            c.addWidget(card)

        c.addWidget(MutedLabel(
            tr('点击选择预设方案，自动覆盖性能页中的相关参数。'), 8,
            color=T.INK_4))
        c.addStretch()

    def _update_preset_card_style(self, key):
        """更新预设卡片样式（选中/未选中）"""
        info = self._PRESET_INFO[key]
        card = self._preset_cards[key]
        rb = self._preset_radios[key]
        if rb.isChecked():
            card.setStyleSheet(f'''
                QFrame#preset_card_{key} {{
                    background: {info['bg']};
                    border-radius: {T.R_LG}px;
                    border: 1.5px solid {info['color']};
                }}
            ''')
        else:
            card.setStyleSheet(f'''
                QFrame#preset_card_{key} {{
                    background: {T.WHITE};
                    border-radius: {T.R_LG}px;
                    border: 1px solid {T.LINE};
                }}
                QFrame#preset_card_{key}:hover {{
                    border: 1px solid {info['color']};
                    background: {T.BLUE_050};
                }}
            ''')

    def _select_preset(self, key):
        """选择预设方案并立即应用"""
        self._preset_radios[key].setChecked(True)
        # 更新所有卡片样式
        for k in self._preset_cards:
            self._update_preset_card_style(k)
        # 立即应用
        self._apply_preset(key)

    def _apply_preset(self, key):
        """应用预设到 config 并保存"""
        preset = PRESETS.get(key)
        if not preset:
            return
        for k, v in preset.items():
            config[k] = v
        save_config(config)

    def _make_card(self):
        """统一风格的白色卡片。"""
        return Card('settingCard')

    def _build_provider_tab(self):
        c = self.content_container

        c.addWidget(SectionTitle(tr('翻译引擎'), 9, accent=T.BLUE_400))

        # 引擎图标行
        row = QHBoxLayout()
        row.setSpacing(10)
        for key in _providers():
            btn = QPushButton()
            btn.setIcon(_load_provider_icon(key, 40))
            btn.setIconSize(QSize(40, 40))
            btn.setFixedSize(52, 52)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(_providers()[key]['name'])
            btn.setProperty('provider_key', key)
            btn.setStyleSheet(self._provider_btn_qss(False))
            btn.clicked.connect(lambda checked, k=key: self._on_provider_clicked(k))
            self._provider_btns[key] = btn
            row.addWidget(btn)
        row.addStretch()
        c.addLayout(row)

        # 引擎名
        self.provider_name_label = BodyLabel('', 9, color=T.INK_3)
        self.provider_name_label.setAlignment(Qt.AlignCenter)
        self.provider_name_label.setWordWrap(True)
        self.provider_name_label.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Preferred)
        c.addWidget(self.provider_name_label)

        # API 容器
        self.api_container = QFrame()
        self.api_container.setStyleSheet('background: transparent;')
        self.api_layout = QVBoxLayout(self.api_container)
        self.api_layout.setContentsMargins(0, 0, 0, 0)
        self.api_layout.setSpacing(8)
        c.addWidget(self.api_container)

        # 测试
        t_row = QHBoxLayout()
        t_btn = QPushButton(tr('测试翻译'))
        t_btn.setCursor(Qt.PointingHandCursor)
        t_btn.setFont(T.font(9))
        t_btn.setStyleSheet(T.btn_secondary())
        t_btn.clicked.connect(self._test_translation)
        t_row.addStretch()
        t_row.addWidget(t_btn)
        t_row.addStretch()
        c.addLayout(t_row)

        c.addStretch()

        # 刷新引擎高亮
        self._refresh_provider_ui(self.current_provider)
        self._rebuild_api_form(self.current_provider)

    @staticmethod
    def _provider_btn_qss(selected):
        if selected:
            return f'''
                QPushButton {{
                    border: 2px solid {T.BLUE_600};
                    border-radius: 26px;
                    padding: 0;
                    background: {T.BLUE_050};
                }}
            '''
        return f'''
            QPushButton {{
                border: 2px solid transparent;
                border-radius: 26px;
                padding: 0; background: transparent;
            }}
            QPushButton:hover {{
                border: 2px solid {T.BLUE_300};
                background: {T.BLUE_050};
            }}
        '''

    def _on_provider_clicked(self, key):
        self.current_provider = key
        self._refresh_provider_ui(key)
        self._rebuild_api_form(key)
        config['translation_source'] = key
        save_config(config)

    def _refresh_provider_ui(self, key):
        for k, btn in self._provider_btns.items():
            btn.setStyleSheet(self._provider_btn_qss(k == key))
        name = tr(_providers().get(key, {}).get('name', key))
        desc = tr(_providers().get(key, {}).get('desc', ''))
        if hasattr(self, 'provider_name_label'):
            self.provider_name_label.setText(f'{name}  —  {desc}')

    def _rebuild_api_form(self, provider_key):
        if not hasattr(self, 'api_layout'):
            return
        self._ai_key_edit = None
        while self.api_layout.count():
            item = self.api_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    s = item.layout().takeAt(0)
                    if s.widget():
                        s.widget().deleteLater()

        needs_key = _providers().get(provider_key, {}).get('needs_key', False)
        if not needs_key:
            tip = QLabel(tr('✓ 此翻译源无需配置 API Key，可直接使用'))
            tip.setStyleSheet(T.text(T.OK, size=9))
            self.api_layout.addWidget(tip)
            return

        k_lbl = QLabel(tr('API 密钥'))
        k_lbl.setFont(QFont('Microsoft YaHei', 8))
        k_lbl.setStyleSheet(T.text(T.INK_3))
        self.api_layout.addWidget(k_lbl)

        if provider_key == 'baidu':
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            l1 = QLabel('AppID'); l1.setFixedWidth(42); l1.setStyleSheet(T.text(T.INK_3, size=9))
            e1 = QLineEdit(); e1.setPlaceholderText(tr('百度 AppID'))
            e1.setText(config.get('baidu', {}).get('appid', ''))
            e1.textChanged.connect(lambda v: config.__setitem__('baidu', {**config.get('baidu', {}), 'appid': v}))
            r1.addWidget(l1); r1.addWidget(e1)
            self.api_layout.addLayout(r1)

            r2 = QHBoxLayout()
            r2.setSpacing(6)
            l2 = QLabel('Secret'); l2.setFixedWidth(42); l2.setStyleSheet(T.text(T.INK_3, size=9))
            e2 = QLineEdit(); e2.setPlaceholderText(tr('百度 Secret Key')); e2.setEchoMode(QLineEdit.Password)
            e2.setText(config.get('baidu', {}).get('secret', ''))
            e2.textChanged.connect(lambda v: config.__setitem__('baidu', {**config.get('baidu', {}), 'secret': v}))
            r2.addWidget(l2); r2.addWidget(e2)
            self.api_layout.addLayout(r2)

        elif provider_key == 'youdao':
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            l1 = QLabel('AppID'); l1.setFixedWidth(42); l1.setStyleSheet(T.text(T.INK_3, size=9))
            e1 = QLineEdit(); e1.setPlaceholderText(tr('有道 AppID（应用ID）'))
            e1.setText(config.get('youdao', {}).get('appid', ''))
            e1.textChanged.connect(lambda v: config.__setitem__('youdao', {**config.get('youdao', {}), 'appid': v}))
            r1.addWidget(l1); r1.addWidget(e1)
            self.api_layout.addLayout(r1)

            r2 = QHBoxLayout()
            r2.setSpacing(6)
            l2 = QLabel('Secret'); l2.setFixedWidth(42); l2.setStyleSheet(T.text(T.INK_3, size=9))
            e2 = QLineEdit(); e2.setPlaceholderText(tr('有道 Secret Key（应用密钥）')); e2.setEchoMode(QLineEdit.Password)
            e2.setText(config.get('youdao', {}).get('secret', ''))
            e2.textChanged.connect(lambda v: config.__setitem__('youdao', {**config.get('youdao', {}), 'secret': v}))
            r2.addWidget(l2); r2.addWidget(e2)
            self.api_layout.addLayout(r2)

            tip = QLabel(tr('注册地址：https://ai.youdao.com/console/  免费额度 48 万字符/月'))
            tip.setStyleSheet(T.text(T.INK_4, size=8))
            self.api_layout.addWidget(tip)

        elif provider_key == 'deepl':
            r = QHBoxLayout()
            r.setSpacing(6)
            l3 = QLabel('Key'); l3.setFixedWidth(42); l3.setStyleSheet(T.text(T.INK_3, size=9))
            e3 = QLineEdit(); e3.setPlaceholderText('DeepL API Key'); e3.setEchoMode(QLineEdit.Password)
            e3.setText(config.get('deepl', {}).get('api_key', ''))
            e3.textChanged.connect(lambda v: config.__setitem__('deepl', {'api_key': v}))
            r.addWidget(l3); r.addWidget(e3)
            self.api_layout.addLayout(r)

        elif provider_key == 'ai':
            ai_cfg = config.get('ai', {})

            # API 地址
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            la = QLabel(tr('地址')); la.setFixedWidth(42); la.setStyleSheet(T.text(T.INK_3, size=9))
            ea = QLineEdit(); ea.setPlaceholderText('https://api.openai.com/v1')
            ea.setText(ai_cfg.get('base_url', ''))
            ea.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'base_url': v}))
            r1.addWidget(la); r1.addWidget(ea)
            self.api_layout.addLayout(r1)

            # API Key
            r2 = QHBoxLayout()
            r2.setSpacing(6)
            lk = QLabel('Key'); lk.setFixedWidth(42); lk.setStyleSheet(T.text(T.INK_3, size=9))
            ek = QLineEdit(); ek.setPlaceholderText('sk-...'); ek.setEchoMode(QLineEdit.Password)
            ek.setText(ai_cfg.get('api_key', ''))
            ek.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'api_key': v}))
            self._ai_key_edit = ek
            r2.addWidget(lk); r2.addWidget(ek)
            self.api_layout.addLayout(r2)

            # 模型
            r3 = QHBoxLayout()
            r3.setSpacing(6)
            lm = QLabel(tr('模型')); lm.setFixedWidth(42); lm.setStyleSheet(T.text(T.INK_3, size=9))
            em = QLineEdit(); em.setPlaceholderText('gpt-4o-mini / deepseek-chat / doubao-...')
            em.setText(ai_cfg.get('model', ''))
            em.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'model': v}))
            r3.addWidget(lm); r3.addWidget(em)
            self.api_layout.addLayout(r3)

            # 预设快捷按钮
            preset_row = QHBoxLayout()
            preset_row.setSpacing(6)
            preset_lbl = QLabel(tr('快速预设:'))
            preset_lbl.setStyleSheet(T.text(T.INK_4, size=8))
            preset_row.addWidget(preset_lbl)

            for name, url, model in [
                ('OpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'),
                ('DeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'),
                ('豆包', 'https://ark.cn-beijing.volces.com/api/v3', 'doubao-pro-32k'),
                ('OpenCode', 'http://127.0.0.1:3425/v1', 'auto/deepseek-v4.1-flash'),
                ('硅基流动', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-7B-Instruct'),
                ('智谱', 'https://open.bigmodel.cn/api/paas/v4', 'glm-4-flash'),
                ('Ollama', 'http://127.0.0.1:11434/v1', 'qwen2.5:7b'),
            ]:
                btn = QPushButton(tr(name))
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFont(T.font(8))
                btn.setStyleSheet(T.btn_chip(T.BLUE_700))
                btn.clicked.connect(lambda checked, u=url, m=model, e=ea, em=em: (
                    e.setText(u), em.setText(m)
                ))
                preset_row.addWidget(btn)
            preset_row.addStretch()
            self.api_layout.addLayout(preset_row)

    def _test_translation(self):
        from shiyi.translation import translate_one
        text = 'Hello, world!'
        result = translate_one(text, 'en', 'zh-CN', self.current_provider)
        _show_message_box(self, QMessageBox.Information, tr('测试结果'),
                          f'"{text}" → "{result}"')

    def focus_ai_key(self):
        """把焦点放到 AI Key 输入框，方便用户直接粘贴"""
        edit = getattr(self, '_ai_key_edit', None)
        if edit is None:
            return
        edit.setFocus(Qt.OtherFocusReason)
        edit.selectAll()
        try:
            scroll = self.findChild(QScrollArea)
            if scroll is not None:
                scroll.ensureWidgetVisible(edit, 0, 80)
        except Exception:
            pass

    # ============== 性能页 ==============

    def _build_perf_tab(self):
        dxgi_available = _dxgi_available()
        cache_available = _cache_available()
        adv_ocr_available = _adv_ocr_available()
        c = self.content_container

        # ========== 开关项 ==========
        items = [
            ('OCR 预热', '启动后台线程提前加载 OCR 模型，避免首次翻译卡顿',
                'ocr_warmup', True),
            ('画面变化检测', '全屏模式下仅在画面变化时重新翻译，节省资源',
                'frame_hash', True),
            ('动态循环间隔', '根据处理速度动态调整截图间隔',
                'dyn_interval', True),
            ('过滤 URL/代码', '过滤 URL、路径、代码符号等无意义内容',
                'filter_url_meaningless', True),
        ]

        for title, desc, key, default in items:
            card = self._make_card()
            card_lay = QHBoxLayout(card)
            card_lay.setContentsMargins(16, 14, 16, 14)
            card_lay.setSpacing(14)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)
            t_lbl = TitleLabel(tr(title), 10)
            d_lbl = MutedLabel(tr(desc))
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(d_lbl)
            card_lay.addLayout(txt_col, 1)

            cb = QCheckBox()
            cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            cb.setFixedSize(34, 34)
            cb.setMinimumSize(34, 34)
            val = config.get(key, default)
            cb.setChecked(val)
            cb.toggled.connect(lambda b, k=key: self._on_perf_toggle(k, b))
            card_lay.addWidget(cb, 0, Qt.AlignTop)

            c.addWidget(card)

        # ========== 黄金级引擎（高级） ==========
        gold_card = self._make_card()
        gold_lay = QVBoxLayout(gold_card)
        gold_lay.setContentsMargins(16, 14, 16, 14)
        gold_lay.setSpacing(8)

        gold_title_row = QHBoxLayout()
        gold_title_row.setSpacing(8)
        gold_title = TitleLabel(tr('黄金级引擎（高级）'), 10)
        gold_title_row.addWidget(gold_title)
        gold_title_row.addStretch()
        # 引擎可用性状态徽标
        for txt, ok in (
            ('DXGI: ' + (tr('可用') if dxgi_available else tr('未安装')), dxgi_available),
            (tr('缓存可用') if cache_available else tr('缓存缺失'), cache_available),
            (tr('多尺度可用') if adv_ocr_available else tr('多尺度缺失'), adv_ocr_available),
        ):
            gold_title_row.addWidget(
                Badge(txt, T.OK if ok else T.DANGER_DEEP))
        gold_lay.addLayout(gold_title_row)

        gold_desc = MutedLabel(
            '黄金级引擎通过 DXGI 高速截图、增量 OCR、多尺度识别与翻译缓存，'
            '显著提升全屏翻译的速度与准确率。若关闭所有开关，将回退到旧的 mss + RapidOCR 方案。'
        )
        gold_lay.addWidget(gold_desc)

        # 截图引擎选择（单选）
        cap_row = QHBoxLayout()
        cap_row.setSpacing(10)
        cap_lbl = QLabel(tr('截图引擎'))
        cap_lbl.setStyleSheet(T.text(T.INK_2, size=9))
        cap_lbl.setMinimumWidth(120)
        cap_lbl.setMaximumWidth(120)
        cap_row.addWidget(cap_lbl)
        self._cap_engine_group = QButtonGroup(self)
        self._cap_engine_group.setExclusive(True)
        cur_engine = config.get('capture_engine', 'dxgi')
        for key, name in (('dxgi', tr('DXGI 高速（推荐）')),
                          ('mss', tr('mss 兼容（旧方案）'))):
            rb = QRadioButton(name)
            rb.setFont(QFont('Microsoft YaHei', 9))
            # DXGI 不可用时禁用对应选项
            if key == 'dxgi' and not dxgi_available:
                rb.setEnabled(False)
                rb.setToolTip(tr('未安装 dxcam，无法使用 DXGI 引擎'))
            else:
                rb.setChecked(cur_engine == key)
            rb.toggled.connect(lambda checked, k=key: self._on_capture_engine_change(k, checked))
            self._cap_engine_group.addButton(rb)
            cap_row.addWidget(rb)
        cap_row.addStretch()
        gold_lay.addLayout(cap_row)

        # 黄金级引擎开关项（内联卡片）
        gold_items = [
            ('翻译结果缓存', 'SQLite 持久化缓存译文：视觉小说长期复用；页面翻译 / 创意工坊 3 分钟过期，点「清空」或退出时立即清理',
                'enable_cache', True, cache_available),
            ('增量 OCR（脏矩形）', '仅识别屏幕变化区域，全屏翻译速度提升显著',
                'enable_incremental_ocr', True, dxgi_available),
            ('多尺度识别', '低分辨率快速检测 + 小字体区域高清重识别',
                'enable_multi_scale', True, adv_ocr_available),
            ('时空滤波', '连续多帧确认文本稳定性，过滤 OCR 单帧抖动',
                'enable_temporal_filter', True, adv_ocr_available),
        ]
        for title, desc, key, default, dep_ok in gold_items:
            row = QHBoxLayout()
            row.setSpacing(10)
            t_col = QVBoxLayout()
            t_col.setSpacing(2)
            t_col.addWidget(TitleLabel(tr(title), 9))
            t_col.addWidget(MutedLabel(tr(desc)))
            row.addLayout(t_col, 1)
            cb = QCheckBox()
            cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            cb.setFixedSize(34, 34)
            cb.setMinimumSize(34, 34)
            val = bool(config.get(key, default))
            cb.setChecked(val)
            if not dep_ok:
                cb.setEnabled(False)
                cb.setToolTip(tr('依赖模块未安装，无法启用'))
            cb.toggled.connect(lambda b, k=key: self._on_perf_toggle(k, b))
            row.addWidget(cb, 0, Qt.AlignTop)
            gold_lay.addLayout(row)

        # 黄金级引擎参数滑块
        self._add_slider_to_layout(gold_lay, tr('时空滤波确认帧数'),
            'temporal_confirm_frames', 1, 5, 2, 1,
            fmt=lambda v: tr('{v}帧', v=v),
            tip=tr('连续多少帧识别到相同文本才输出；1=立即输出，3=最稳定但延迟略增'))
        self._add_slider_to_layout(gold_lay, tr('脏矩形网格大小'),
            'dirty_block_size', 16, 64, 32, 4,
            fmt=lambda v: f'{v}px',
            tip=tr('增量 OCR 的检测网格大小；越小越精细但 CPU 占用更高'))
        self._add_slider_to_layout(gold_lay, tr('脏矩形 MAD 阈值'),
            'dirty_threshold', 3, 20, 8, 1,
            fmt=lambda v: str(v),
            tip=tr('像素差均值超过此值才判定为变化；越小越敏感，越大越抗噪'))
        self._add_slider_to_layout(gold_lay, tr('多尺度检测宽度'),
            'multi_scale_detect_width', 480, 960, 640, 32,
            fmt=lambda v: f'{v}px',
            tip=tr('低分辨率检测阶段的目标宽度；越小越快但可能漏小字'))

        c.addWidget(gold_card)

        # ========== OCR 全屏参数 ==========
        ocr_fs_card = self._make_card()
        ocr_fs_lay = QVBoxLayout(ocr_fs_card)
        ocr_fs_lay.setContentsMargins(16, 14, 16, 14)
        ocr_fs_lay.setSpacing(8)
        fs_title = SectionTitle(tr('OCR 参数 - 全屏模式'), 10)
        ocr_fs_lay.addWidget(fs_title)

        # 全屏分辨率上限
        self._add_slider_to_layout(ocr_fs_lay, tr('分辨率上限 (像素)'),
            'ocr_max_width', 768, 1536, 1152, 64,
            fmt=lambda v: f'{v}px',
            tip=tr('更小 = 更快，但可能降低小字识别率；1088~1280 为推荐范围'))

        # 全屏 box_thresh
        self._add_slider_to_layout(ocr_fs_lay, tr('检测阈值 (box_thresh)'),
            'ocr_box_thresh', 30, 80, 55, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('越高 = 越快但可能漏字；0.50~0.65 为推荐范围'))

        # 全屏 unclip_ratio
        self._add_slider_to_layout(ocr_fs_lay, tr('框扩展比 (unclip_ratio)'),
            'ocr_unclip_ratio', 10, 25, 18, 1,
            fmt=lambda v: f'{v/10:.1f}',
            tip=tr('检测框扩展倍数；1.5~2.0 为推荐范围'))

        # 全屏 text_score
        self._add_slider_to_layout(ocr_fs_lay, tr('文本置信度 (text_score)'),
            'ocr_text_score', 30, 70, 45, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('低于此值的识别结果被过滤；0.40~0.55 为推荐范围'))

        # OCR 置信度过滤阈值
        self._add_slider_to_layout(ocr_fs_lay, tr('结果过滤阈值 (conf)'),
            'ocr_conf_threshold', 20, 70, 40, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('OCR 置信度低于此值的结果被丢弃；0.30~0.50 为推荐范围'))

        c.addWidget(ocr_fs_card)

        # ========== OCR 字幕参数 ==========
        ocr_sub_card = self._make_card()
        ocr_sub_lay = QVBoxLayout(ocr_sub_card)
        ocr_sub_lay.setContentsMargins(16, 14, 16, 14)
        ocr_sub_lay.setSpacing(8)
        sub_title = SectionTitle(tr('OCR 参数 - 字幕模式（选区/窗口）'), 10)
        ocr_sub_lay.addWidget(sub_title)

        # 字幕分辨率上限
        self._add_slider_to_layout(ocr_sub_lay, tr('分辨率上限 (像素)'),
            'ocr_max_width_subtitle', 512, 1152, 800, 64,
            fmt=lambda v: f'{v}px',
            tip=tr('字幕区域小，640~960px 足够且更快'))

        # 字幕 box_thresh
        self._add_slider_to_layout(ocr_sub_lay, tr('检测阈值 (box_thresh)'),
            'ocr_box_thresh_subtitle', 40, 85, 65, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('字幕字体大，可用高阈值加速；0.60~0.70 为推荐范围'))

        # 字幕 unclip_ratio
        self._add_slider_to_layout(ocr_sub_lay, tr('框扩展比 (unclip_ratio)'),
            'ocr_unclip_ratio_subtitle', 10, 25, 15, 1,
            fmt=lambda v: f'{v/10:.1f}',
            tip=tr('字幕字体大，减少框扩展加速；1.3~1.8 为推荐范围'))

        # 字幕 text_score
        self._add_slider_to_layout(ocr_sub_lay, tr('文本置信度 (text_score)'),
            'ocr_text_score_subtitle', 35, 75, 50, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('0.45~0.55 为推荐范围'))

        c.addWidget(ocr_sub_card)

        # ========== 循环速度 ==========
        speed_card = self._make_card()
        speed_lay = QVBoxLayout(speed_card)
        speed_lay.setContentsMargins(16, 14, 16, 14)
        speed_lay.setSpacing(8)
        speed_title = SectionTitle(tr('循环速度'), 10)
        speed_lay.addWidget(speed_title)

        # 字幕模式循环间隔
        self._add_slider_to_layout(speed_lay, tr('字幕模式循环间隔 (ms)'),
            'subtitle_interval_ms', 100, 500, 200, 10,
            fmt=lambda v: f'{v}ms',
            tip=tr('选区/窗口模式的基础检测间隔；越小越快但 CPU 占用越高'))

        # 全屏模式循环间隔
        self._add_slider_to_layout(speed_lay, tr('全屏模式循环间隔 (ms)'),
            'fullscreen_interval_ms', 200, 1000, 350, 10,
            fmt=lambda v: f'{v}ms',
            tip=tr('全屏模式的基础检测间隔'))

        # 画面变化敏感度
        self._add_slider_to_layout(speed_lay, tr('画面变化敏感度 (MAD阈值)'),
            'frame_hash_threshold', 2, 15, 4, 1,
            fmt=lambda v: str(v),
            tip=tr('全屏模式专用；越小越敏感（2=极敏感，8=迟钝）；字幕模式跳过此检测'))

        # 帧确认数
        self._add_slider_to_layout(speed_lay, tr('帧确认数'),
            'frame_confirm_frames', 1, 5, 2, 1,
            fmt=lambda v: tr('{v}帧', v=v),
            tip=tr('连续多少帧变化才触发翻译；1=立即触发，2=避免单帧噪声；字幕模式固定为1'))

        c.addWidget(speed_card)

        # ========== 段落合并 ==========
        merge_card = self._make_card()
        merge_lay = QVBoxLayout(merge_card)
        merge_lay.setContentsMargins(16, 14, 16, 14)
        merge_lay.setSpacing(8)
        merge_title = SectionTitle(tr('段落合并算法'), 10)
        merge_lay.addWidget(merge_title)

        # 相对行距合并阈值
        self._add_slider_to_layout(merge_lay, tr('相对行距阈值 (rel_gap)'),
            'merge_rel_gap', 50, 200, 120, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('行距/行高的最大比值；1.0=紧贴，1.5=宽松，2.0=极宽松；越大越容易合并'))

        # 硬断阈值
        self._add_slider_to_layout(merge_lay, tr('硬断阈值 (hard_cut)'),
            'merge_hard_cut_gap', 150, 350, 200, 10,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('行距超过此值时绝对断开；应大于相对行距阈值'))

        # 左缩进差
        self._add_slider_to_layout(merge_lay, tr('左缩进差阈值 (rel_indent)'),
            'merge_rel_indent', 50, 300, 150, 10,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('左缩进差/行高的最大比值；1.5=允许1.5倍行高的缩进差'))

        # 字号差
        self._add_slider_to_layout(merge_lay, tr('字号差阈值 (size_diff)'),
            'merge_size_diff', 20, 80, 40, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('相邻行字号差最大比值；0.4=允许40%字号差异'))

        # x重叠
        self._add_slider_to_layout(merge_lay, tr('水平重叠阈值 (x_overlap)'),
            'merge_x_overlap', 20, 80, 45, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('相邻行水平重叠最小比值；0.45=需45%重叠才合并'))

        c.addWidget(merge_card)

        c.addStretch()

    def _add_slider_to_layout(self, layout, title, config_key, min_val, max_val, default, step, fmt=None, tip=None):
        """通用滑块组件：添加到指定 layout

        Args:
            layout: 目标 QVBoxLayout
            title: 显示标题
            config_key: config 字典中的键名
            min_val, max_val, default, step: 滑块参数
            fmt: 格式化函数 v -> str
            tip: 提示文字
        """
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = BodyLabel(title, 9)
        lbl.setMinimumWidth(104)
        lbl.setMaximumWidth(124)
        slider = QSlider(Qt.Horizontal)
        slider.setMinimum(min_val)
        slider.setMaximum(max_val)
        slider.setSingleStep(step)
        cur_val = int(config.get(config_key, default))
        slider.setValue(cur_val)
        val_lbl = ValuePill(fmt(cur_val) if fmt else str(cur_val))
        val_lbl.setFixedWidth(64)

        def on_change(v):
            val_lbl.setText(fmt(v) if fmt else str(v))
            config[config_key] = v
            save_config(config)

        slider.valueChanged.connect(on_change)
        row.addWidget(lbl)
        row.addWidget(slider, 1)
        row.addWidget(val_lbl)
        layout.addLayout(row)

        if tip:
            layout.addWidget(MutedLabel(tip, 8, color=T.INK_4))

    def _on_perf_toggle(self, key, value):
        config[key] = value
        save_config(config)

    def _on_capture_engine_change(self, engine_key, checked):
        """截图引擎切换：dxgi / mss

        仅在单选按钮被选中时写入配置。切换到 mss 时建议同步关闭
        增量 OCR（依赖 DXGI 帧差），但保留其他黄金级能力（缓存、多尺度、时空滤波）。
        """
        if not checked:
            return
        config['capture_engine'] = engine_key
        if engine_key == 'mss' and config.get('enable_incremental_ocr', True):
            config['enable_incremental_ocr'] = False
        save_config(config)

    # ============== 初始化 ==============

    def _on_reset_defaults(self):
        """点击「初始化」后弹出引导对话框，完成后自动重启应用

        重启原因：语言切换、预设参数等需要全新进程才能确保所有 UI 文本、
        OCR 参数、缓存等完全重新加载，避免半刷新状态。

        「初始化」只重置界面偏好与参数，**不碰 API Key**：
        Key 是用户花钱配的凭据，不属于界面偏好，重置掉等于让用户重新
        申请一遍。凭据原样保留，只有真正「恢复出厂设置」才清除。
        """
        from shiyi.ui.welcome_wizard import WelcomeWizard
        # 先重置 config 到默认值（但保留 first_run_completed 与所有凭据）
        import copy
        defaults = copy.deepcopy(DEFAULT_CONFIG)
        first_run_flag = config.get('first_run_completed', True)
        # 保留各引擎的密钥 / AppID / Secret
        creds = {}
        for key in ('ai', 'baidu', 'youdao', 'deepl', 'mymemory'):
            old = config.get(key)
            if isinstance(old, dict):
                creds[key] = copy.deepcopy(old)
        config.clear()
        config.update(defaults)
        config['first_run_completed'] = first_run_flag
        for key, val in creds.items():
            merged = dict(config.get(key) or {})
            merged.update(val)
            config[key] = merged
        save_config(config)

        # 弹出引导对话框（is_reset=True 显示「初始化设置」标题）
        # self 是 SettingsPanel，self.window() 是主窗口 SettingsWindow
        main_win = self.window()
        wizard = WelcomeWizard(main_win, is_reset=True)
        # 隐藏主窗口（含 SettingsPanel），让引导对话框独占屏幕
        main_win.hide()
        # wizard._finish() 会通过 QApplication.exit(RESTART_EXIT_CODE) 触发应用重启
        # exec() 返回后进程即将退出，无需执行后续 UI 操作
        wizard.exec()
        return

    # ============== 界面页 ==============

    def _build_ui_tab(self):
        c = self.content_container

        # 翻译弹层样式
        style_card = self._make_card()
        s_lay = QVBoxLayout(style_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(8)

        t = SectionTitle(tr('翻译弹层样式'), 10)
        s_lay.addWidget(t)

        # 匹配原字体大小
        match_font_row = QHBoxLayout()
        match_font_row.setSpacing(10)
        mf_lbl = BodyLabel(tr('匹配原字体大小'), 9)
        mf_lbl.setMinimumWidth(115)
        match_font_cb = QCheckBox()
        match_font_cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        match_font_cb.setFixedSize(34, 34)
        match_font_cb.setMinimumSize(34, 34)
        match_font_cb.setChecked(config.get('match_original_font', True))
        match_font_cb.toggled.connect(lambda v: (
            config.__setitem__('match_original_font', v),
            save_config(config),
        ))
        match_font_row.addWidget(mf_lbl)
        match_font_row.addWidget(match_font_cb)
        match_font_row.addStretch()
        s_lay.addLayout(match_font_row)

        # 背景不透明度
        self._add_slider_to_layout(s_lay, tr('背景不透明度'),
            'overlay_opacity', 30, 100, 85, 1,
            fmt=lambda v: f'{v}%',
            tip=tr('弹层背景透明度，值越大越不透明；85% 为默认'))

        # 字号比例
        self._add_slider_to_layout(s_lay, tr('字号比例'),
            'font_scale', 50, 150, 72, 1,
            fmt=lambda v: f'{v}%',
            tip=tr('翻译文字大小缩放；100% = 与原字号完全一致'))

        # 背景圆角
        self._add_slider_to_layout(s_lay, tr('背景圆角'),
            'overlay_border_radius', 0, 20, 5, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层背景圆角大小；0 = 直角，10 = 中等圆角'))

        # 水平 padding
        self._add_slider_to_layout(s_lay, tr('水平边距 (X)'),
            'overlay_pad_x', 4, 30, 14, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层左右内边距；值越大越宽'))

        # 垂直 padding
        self._add_slider_to_layout(s_lay, tr('垂直边距 (Y)'),
            'overlay_pad_y', 2, 30, 12, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层上下内边距；值越大越高'))

        # 弹层最小间距
        self._add_slider_to_layout(s_lay, tr('弹层最小间距'),
            'overlay_min_gap', 0, 30, 4, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('相邻弹层之间的最小距离；防止叠加'))

        # 位置容差（复用）
        self._add_slider_to_layout(s_lay, tr('位置复用容差'),
            'overlay_pos_tolerance', 10, 80, 30, 2,
            fmt=lambda v: f'{v}px',
            tip=tr('同位置文字判定距离；值越大越容易复用旧标签（减少闪烁）'))

        c.addWidget(style_card)

        # 一页式译文汇总页
        read_card = self._make_card()
        r_lay = QVBoxLayout(read_card)
        r_lay.setContentsMargins(16, 14, 16, 14)
        r_lay.setSpacing(8)
        rt = SectionTitle(tr('译文汇总页'), 10)
        r_lay.addWidget(rt)
        r_lay.addWidget(MutedLabel(tr(
            '当前为点按翻译模式：点一次悬浮球，截屏一次并翻译一次，译文汇总在左侧页面。')))
        self._add_slider_to_layout(r_lay, tr('汇总页字号'),
            'reading_font_size', 9, 16, 12, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('字号对新追加的译文生效；已有条目保持原字号'))
        self._add_slider_to_layout(r_lay, tr('汇总页宽度'),
            'reading_panel_width', 360, 900, 560, 20,
            fmt=lambda v: f'{v}px',
            tip=tr('下一次开始翻译时按新宽度重新定位'))

        self.reading_passthrough_cb = QCheckBox(tr('译文页鼠标穿透（不挡 Steam 操作）'))
        self.reading_passthrough_cb.setFont(T.font(9))
        self.reading_passthrough_cb.setChecked(
            self._reading_page.is_passthrough() if self._reading_page else True)
        if self._on_reading_passthrough:
            self.reading_passthrough_cb.toggled.connect(self._on_reading_passthrough)
        r_lay.addWidget(self.reading_passthrough_cb)
        r_lay.addWidget(MutedLabel(tr(
            '开启：译文页照常显示但鼠标点击/滚轮穿透到下层；关闭：可选中、滚动译文。'
            '也可点悬浮球右键切换。')))

        self.reading_opaque_cb = QCheckBox(tr('译文页深蓝实底背景（关掉为半透明）'))
        self.reading_opaque_cb.setFont(T.font(9))
        self.reading_opaque_cb.setChecked(
            self._reading_page.is_opaque() if self._reading_page else False)
        if self._on_reading_opaque:
            self.reading_opaque_cb.toggled.connect(self._on_reading_opaque)
        r_lay.addWidget(self.reading_opaque_cb)
        r_lay.addWidget(MutedLabel(tr(
            '两种都是深空蓝底，和病毒风险面板一致；实底更清晰，半透明能透出背后的游戏画面。')))
        c.addWidget(read_card)

        # 快捷方式说明
        sc_card = self._make_card()
        sc_lay = QVBoxLayout(sc_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(8)

        sc_lay.addWidget(SectionTitle(tr('快捷键'), 10))

        for sc, desc in [
            ('F6', tr('开始/停止翻译')),
            ('Esc', tr('停止当前翻译任务')),
            ('右键', tr('悬浮球菜单：回到设置 / 停止 / 译文页穿透切换 / 退出')),
        ]:
            r = QHBoxLayout()
            k_lbl = KeyCap(sc)
            k_lbl.setFixedWidth(44)
            d_lbl = BodyLabel(desc, 9)
            r.addWidget(k_lbl)
            r.addWidget(d_lbl)
            r.addStretch()
            sc_lay.addLayout(r)
        c.addWidget(sc_card)

        c.addStretch()

    # ============== 开发者页 ==============

    def _build_developer_tab(self):
        c = self.content_container

        # 警告提示
        warn_card = self._make_card()
        w_lay = QVBoxLayout(warn_card)
        w_lay.setContentsMargins(16, 14, 16, 14)
        w_lay.setSpacing(6)

        w_title = QHBoxLayout()
        w_icon = QLabel('⚠️')
        w_icon.setFixedWidth(24)
        w_t = TitleLabel(tr('开发者选项'), 11)
        w_t.setStyleSheet(T.text(T.DANGER_DEEP))
        w_title.addWidget(w_icon)
        w_title.addWidget(w_t)
        w_title.addStretch()
        w_lay.addLayout(w_title)

        w_desc = QLabel(tr('以下选项用于开发者调试或发布前恢复出厂状态，普通用户请勿使用。'))
        w_desc.setStyleSheet(T.text(T.INK_3, size=9))
        w_desc.setWordWrap(True)
        w_lay.addWidget(w_desc)
        c.addWidget(warn_card)

        # 恢复出厂设置
        reset_card = self._make_card()
        r_lay = QVBoxLayout(reset_card)
        r_lay.setContentsMargins(16, 14, 16, 14)
        r_lay.setSpacing(10)

        r_lay.addWidget(SectionTitle(tr('恢复出厂设置'), 10))

        rd = QLabel(tr('将应用恢复到首次启动时的状态：\n• 清空所有配置（翻译源密钥、参数设置等）\n• 清空翻译结果缓存（SQLite）\n• 所有参数恢复默认值\n• 当前设置面板立即刷新'))
        rd.setStyleSheet(T.text(T.INK_3, size=9))
        rd.setWordWrap(True)
        r_lay.addWidget(rd)

        r_btn_row = QHBoxLayout()
        r_btn_row.addStretch()
        reset_btn = QPushButton(tr('恢复出厂设置'))
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setFixedHeight(38)
        reset_btn.setFont(T.font(10, bold=True))
        reset_btn.setStyleSheet(T.btn_danger(radius=T.R_MD, pad='0 20px', solid=True))
        reset_btn.clicked.connect(self._on_factory_reset)
        r_btn_row.addWidget(reset_btn)
        r_lay.addLayout(r_btn_row)
        c.addWidget(reset_card)

        # 调试信息
        dbg_card = self._make_card()
        d_lay = QVBoxLayout(dbg_card)
        d_lay.setContentsMargins(16, 14, 16, 14)
        d_lay.setSpacing(8)

        d_lay.addWidget(SectionTitle(tr('调试信息'), 10))

        from shiyi import __version__
        from shiyi.dxgi_capture import is_available as dxgi_ok
        from shiyi.translate_cache import stats as cache_stats
        api_snap = api_stats.snapshot()
        info_lines = [
            f'版本: v{__version__}',
            f'DXGI 可用: {"是" if dxgi_ok() else "否"}',
            f'当前翻译源: {config.get("translation_source", "unknown")}',
            f'截图引擎: {config.get("capture_engine", "unknown")}',
            f'界面语言: {config.get("language", "zh")}',
            f'API 请求(Token): {api_snap["requests"]} 次 / {api_snap["tokens"]} tokens',
        ]
        try:
            cs = cache_stats()
            info_lines.append(f'翻译缓存: {cs["entries"]} 条 / {cs["size_kb"]} KB')
            from shiyi.cache_policy import EPHEMERAL_PURPOSES
            from shiyi.translate_cache import count as cache_count
            info_lines.append(
                f'短命缓存(3 分钟): {cache_count(EPHEMERAL_PURPOSES)} 条')
        except Exception:
            info_lines.append('翻译缓存: 不可用')
        for line in info_lines:
            d_lay.addWidget(MonoLabel(line, 9))
        c.addWidget(dbg_card)

        c.addStretch()

    def _on_factory_reset(self):
        """恢复出厂设置：清空配置 + 清缓存，不重启

        与「初始化」按钮的区别：
          - 初始化：弹出引导对话框，用户可以选择语言/翻译源/预设后再应用
          - 恢复出厂：直接全部清空到默认值，不重启，当前面板立即刷新
        """
        from PySide6.QtWidgets import QMessageBox

        # 1. 二次确认
        confirm = _show_message_box(
            self,
            QMessageBox.Warning,
            tr('确认恢复出厂设置？'),
            tr('此操作将清空所有设置和翻译缓存。\n\n请确认：\n• 所有翻译源 API 密钥将被删除\n• 所有自定义参数将恢复默认\n• 翻译缓存数据库将清空\n\n此操作无法撤销，是否继续？'),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        # 2. 清空 config 到纯默认值
        import copy
        defaults = copy.deepcopy(DEFAULT_CONFIG)
        config.clear()
        config.update(defaults)
        save_config(config)

        # 3. 清空 SQLite 翻译缓存
        try:
            from shiyi.translate_cache import clear as clear_cache
            clear_cache()
        except Exception:
            pass

        # 4. 清空游戏词典（内存中的）
        try:
            from shiyi.config import game_dict as _gd
            _gd.clear()
        except Exception:
            pass

        # 5. 刷新当前设置面板，让 UI 显示默认值
        self._switch_tab(self._current_tab)

        # 6. 提示完成（不重启）
        _show_message_box(
            self,
            QMessageBox.Information,
            tr('已恢复出厂设置'),
            tr('所有设置已恢复为默认值。'),
            QMessageBox.Ok,
            QMessageBox.Ok
        )


# ============================================================
# 主窗口
# ============================================================

class SettingsWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.overlay = TranslationOverlay()
        self.reading_page = TranslationPage()
        # 深度分析入口挪到译文页底部，点击信号回到主窗口处理
        self.reading_page.workshop_clicked.connect(self._analyze_workshop)
        self.btn_workshop_analyze = self.reading_page.btn_workshop
        self.floating_ball = FloatingBall()
        self.floating_ball.clicked.connect(self.on_ball_clicked)
        self.floating_ball.restore_requested.connect(self.restore_from_tray)
        self.floating_ball.stop_requested.connect(self._ball_stop)
        self.floating_ball.quit_requested.connect(self.quit_app)
        self.floating_ball.passthrough_toggle_requested.connect(
            self._toggle_reading_passthrough)
        self.floating_ball.opaque_toggle_requested.connect(
            self._toggle_reading_opaque)
        self.floating_ball.front_requested.connect(self._reading_bring_front)
        self.floating_ball.reading_collapse_requested.connect(
            self._toggle_reading_collapse)
        self.floating_ball.risk_collapse_requested.connect(
            self._toggle_risk_collapse)
        self.risk_panel = RiskPanel()
        self._last_overlay_geo = None
        self.running = False
        self.worker = None
        self._drag_pos = None
        self.target_hwnd = None
        self.region = None
        self.region_selector = None
        self.mode = 'fullscreen'
        # 实时翻译（视觉小说）用的轮询定时器；页面翻译模式保持 None
        self.timer = None
        # 创意工坊深度分析线程（同一时间只允许一个）
        self.analyzer = None
        self.workshop_dialog = None
        self._workshop_busy = False
        self.logo_icon = load_logo_icon(64)
        self.logo_icon_tight = load_logo_icon_tight(64)
        self.setWindowIcon(self.logo_icon)
        self.initUI()
        self.init_tray()
        # 短命缓存清扫：页面翻译 / 创意工坊每 3 分钟丢掉过期条目，
        # 视觉小说明不参与（见 shiyi/cache_policy.py）
        self._cache_janitor = CacheJanitor(self)
        self._cache_janitor.start()
        # 主窗口先出来，OCR 模型稍后在后台预热，避免启动时抢 CPU。
        QTimer.singleShot(1500, self._preload_ocr)

    def paintEvent(self, event):
        """自定义 paintEvent：彻底清除背景，避免 Windows 下透明窗口出现残影。

        关键要点：
          1. 不调用 super().paintEvent(event)：QWidget 的默认 paintEvent 会根据
             WA_OpaquePaintEvent / WA_NoSystemBackground 做系统级合成，而这些
             属性在 Windows DWM 下不一定可靠，容易留下"复制残影"。
          2. 只用 CompositionMode_Clear 把整窗画成全透明，子控件的 paintEvent
             会紧接着在上面正常绘制。
        """
        p = QPainter(self)
        # 清屏为全透明，不保留任何旧像素
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        p.end()

    def _preload_ocr(self):
        if not config.get('ocr_warmup', True):
            return
        try:
            import threading
            def _warmup():
                try:
                    import numpy as np
                    from shiyi.worker import _get_ocr, _ocr_kwargs
                    ocr = _get_ocr()
                    # 只用小尺寸纯黑图初始化推理链路，避免启动时生成大块随机数组。
                    dummy = np.zeros((480, 640, 3), dtype=np.uint8)
                    ocr(dummy, **_ocr_kwargs())
                except Exception as e:
                    print(f'[预热] OCR 预热完成: {e}')
            threading.Thread(target=_warmup, daemon=True).start()
        except Exception:
            pass

    def initUI(self):
        self.setWindowTitle(tr('译界'))
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.setAttribute(Qt.WA_PaintOnScreen, False)
        # 主窗口可拉伸，设置面板打开时自动加宽
        # 高度：基础态留出「翻译用途」行；创意工坊分析按钮出现时再长高 52px
        self._main_size_base = (560, 578)
        self._main_size_option = (560, 630)
        self._main_size = self._main_size_base
        self._settings_size = (780, 660)
        self.setMinimumSize(560, 530)

        self.setStyleSheet('''
            QWidget { background: transparent; font-family: 'Microsoft YaHei'; }
        ''')

        # ========== 核心容器：自绘底板（圆角 + 发丝线 + 科幻角标） ==========
        # 注意：不用 QGraphicsDropShadowEffect，它和 WA_TranslucentBackground
        # 在 Windows 下组合会触发脏矩形残影 bug（hover 时控件出现"复制残影"）
        container = HudFrame()
        container.setObjectName('container')

        outer_wrapper = QVBoxLayout(self)
        outer_wrapper.setContentsMargins(0, 0, 0, 0)
        outer_wrapper.setSpacing(0)
        outer_wrapper.addWidget(container)

        sm = container.MARGIN
        cl = QVBoxLayout(container)
        cl.setContentsMargins(sm + 20, sm + 16, sm + 20, sm + 16)
        cl.setSpacing(12)

        # ========== 顶部标题栏 ==========
        header = QHBoxLayout()
        header.setSpacing(12)

        logo_inner = QLabel()
        logo_inner.setPixmap(self.logo_icon_tight.pixmap(46, 46))
        logo_inner.setAlignment(Qt.AlignCenter)
        logo_inner.setStyleSheet('background: transparent;')
        header.addWidget(logo_inner)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        app_name = QLabel(tr('译界'))
        app_name.setFont(T.font(16, bold=True))
        app_name.setStyleSheet(T.text(T.INK) + ' letter-spacing: 2px;')
        title_col.addWidget(app_name)

        tagline = QLabel(tr('实时屏幕翻译工具'))
        tagline.setFont(T.font(9))
        tagline.setStyleSheet(T.text(T.INK_3) + ' letter-spacing: 1px;')
        title_col.addWidget(tagline)
        header.addLayout(title_col)

        header.addStretch()

        # 状态角标：版本号（等宽字，科幻感的来源之一）
        ver_lbl = MonoLabel(f'v{__import__("shiyi").__version__}', 8, color=T.INK_4)
        header.addWidget(ver_lbl)

        # 设置按钮
        gear_btn = QPushButton()
        gear_btn.setIcon(_make_gear_icon(20))
        gear_btn.setIconSize(QSize(20, 20))
        gear_btn.setFixedSize(36, 36)
        gear_btn.setCursor(Qt.PointingHandCursor)
        gear_btn.setToolTip(tr('设置'))
        gear_btn.setStyleSheet(T.btn_icon(radius=T.R_MD, size=36))
        gear_btn.clicked.connect(self._show_settings)
        header.addWidget(gear_btn)

        cl.addLayout(header)

        # 装饰分隔
        cl.addWidget(Hairline())

        # ========== 翻译用途（视觉小说 / 页面翻译）+ 创意工坊开关 ==========
        # 用途决定「怎么翻译」：实时轮询 还是 点按截屏；截取范围（全屏/窗口）在下面选。
        purpose_row = QHBoxLayout()
        purpose_row.setSpacing(8)
        purpose_row.addWidget(SectionTitle(tr('翻译用途'), 9))

        self.btn_purpose_vn = self._make_purpose_btn('vn', tr('视觉小说 · 实时'))
        self.btn_purpose_vn.setToolTip(tr('视觉小说：画面一变就自动翻译，适合对话推进的剧情'))
        self.btn_purpose_page = self._make_purpose_btn('page', tr('页面翻译 · 点按'))
        self.btn_purpose_page.setToolTip(tr('页面翻译：点一次悬浮球，截屏一次翻译一次'))
        purpose_row.addWidget(self.btn_purpose_vn)
        purpose_row.addWidget(self.btn_purpose_page)
        purpose_row.addStretch(1)

        # 创意工坊开关：勾选后用途切到「创意工坊」，翻译结束可让 AI 深度分析页面
        self.workshop_cb = QCheckBox(tr('🎮  创意工坊'))
        self.workshop_cb.setFont(T.font(9))
        self.workshop_cb.setCursor(Qt.PointingHandCursor)
        self.workshop_cb.setChecked(bool(config.get('workshop_mode', False)))
        self.workshop_cb.setToolTip(tr(
            '翻译 Steam 创意工坊：勾选后用途切到创意工坊，自动绑定 Steam 窗口；'
            '仅此模式会做病毒 MOD 风险分析，翻译结束后还会多出「AI 深度分析」按钮'))
        self.workshop_cb.setStyleSheet(T.checkbox_qss(box=16, radius=4, accent=T.OK))
        self.workshop_cb.toggled.connect(self._on_workshop_toggled)
        purpose_row.addWidget(self.workshop_cb)

        cl.addLayout(purpose_row)

        # ========== 截取范围 ==========
        sub_row = QHBoxLayout()
        sub_row.setSpacing(6)
        sub_row.addWidget(SectionTitle(tr('截取范围'), 9))
        sub_hint = MonoLabel(tr('全屏 / 窗口'), 8, color=T.INK_4)
        sub_row.addWidget(sub_hint)
        sub_row.addStretch()
        cl.addLayout(sub_row)

        # ========== 语言选择行 ==========
        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)

        self.src_combo = QComboBox()
        self.src_combo.addItems(['auto', 'en', 'ja', 'ko', 'zh-CN', 'fr', 'de', 'es'])
        self.src_combo.setCurrentText(config.get('src_lang', 'auto'))
        self.src_combo.setFont(T.font(10, bold=True))
        self.src_combo.setStyleSheet(T.combo_qss(radius=T.R_MD, pad='9px 14px', font_size='10pt'))

        arrow = QLabel('→')
        arrow.setStyleSheet(T.text(T.BLUE_400, size=15, bold=True))
        arrow.setAlignment(Qt.AlignCenter)

        self.dest_combo = QComboBox()
        self.dest_combo.addItems(['zh-CN', 'en', 'ja', 'ko', 'fr', 'de', 'es'])
        self.dest_combo.setCurrentText(config.get('dest_lang', 'zh-CN'))
        self.dest_combo.setFont(T.font(10, bold=True))
        self.dest_combo.setStyleSheet(self.src_combo.styleSheet())

        lang_row.addWidget(self.src_combo, 1)
        lang_row.addWidget(arrow)
        lang_row.addWidget(self.dest_combo, 1)
        cl.addLayout(lang_row)

        # ========== 模式卡片网格 ==========
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        self.card_fullscreen = ModeCard('fullscreen', tr('全屏翻译'), tr('翻译整个屏幕内容'))
        self.card_window = ModeCard('window', tr('应用窗口翻译'), tr('翻译指定窗口内容'))

        self.card_fullscreen.clicked.connect(self._on_mode_selected)
        self.card_window.clicked.connect(self._on_mode_selected)

        grid.addWidget(self.card_fullscreen, 0, 0)
        grid.addWidget(self.card_window, 0, 1)

        cl.addLayout(grid)

        # ========== 选取翻译 底部操作栏 ==========
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 0, 4, 0)
        action_bar.setSpacing(12)

        # 一句话模式 checkbox
        self.sentence_cb = QCheckBox(tr('一句话模式'))
        self.sentence_cb.setFont(T.font(9))
        self.sentence_cb.setChecked(config.get('sentence_mode', False))
        self.sentence_cb.setStyleSheet(T.checkbox_qss(box=16, radius=4))
        self.sentence_cb.toggled.connect(lambda v: (
            config.__setitem__('sentence_mode', v),
            save_config(config),
        ))
        action_bar.addWidget(self.sentence_cb)

        action_bar.addStretch(1)

        # 注：原来的「🎮 Steam 创意工坊」快捷绑定按钮已升级为上面的
        # 「🎮 创意工坊」开关（勾选即自动绑定 Steam 窗口并切到创意工坊用途）。

        # 重新选框 / 重新选窗按钮（共用样式）
        reselect_style = T.btn_secondary(radius=13, pad='2px 12px')
        self._reselect_slot = QWidget()
        slot_lay = QHBoxLayout(self._reselect_slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(0)

        self.btn_reselect_region = QPushButton(tr('🔄  重新选框'))
        self.btn_reselect_region.setFont(T.font(9))
        self.btn_reselect_region.setCursor(Qt.PointingHandCursor)
        self.btn_reselect_region.setFixedHeight(26)
        self.btn_reselect_region.setStyleSheet(reselect_style)
        self.btn_reselect_region.clicked.connect(self.pick_region)
        slot_lay.addWidget(self.btn_reselect_region)

        self.btn_reselect_window = QPushButton(tr('🔄  重新选择窗口'))
        self.btn_reselect_window.setFont(T.font(9))
        self.btn_reselect_window.setCursor(Qt.PointingHandCursor)
        self.btn_reselect_window.setFixedHeight(26)
        self.btn_reselect_window.setStyleSheet(reselect_style)
        self.btn_reselect_window.clicked.connect(self.pick_window)
        self.btn_reselect_window.hide()
        slot_lay.addWidget(self.btn_reselect_window)

        action_bar.addWidget(self._reselect_slot)
        cl.addLayout(action_bar)
        self._on_mode_selected('fullscreen')
        # 按 config 恢复上次的翻译用途（视觉小说 / 页面翻译 / 创意工坊）
        self._refresh_purpose_ui()

        # ========== 开始翻译按钮 ==========
        self.btn_toggle = QPushButton(tr('▶  开始翻译'))
        self.btn_toggle.setFont(T.font(12, bold=True))
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setFixedHeight(50)
        self.btn_toggle.setStyleSheet(T.btn_primary(radius=T.R_LG, pad='0 28px'))
        self.btn_toggle.clicked.connect(self.toggle_translation)

        # ========== 一键退出（连托盘一起退掉，不等二次确认） ==========
        self.btn_quit = QPushButton(tr('退出'))
        self.btn_quit.setFont(T.font(10, bold=True))
        self.btn_quit.setCursor(Qt.PointingHandCursor)
        self.btn_quit.setFixedSize(92, 50)
        self.btn_quit.setIcon(_make_power_icon(16, T.INK_3))
        self.btn_quit.setIconSize(QSize(16, 16))
        self.btn_quit.setToolTip(tr('完全退出译界：停止翻译并移除托盘图标'))
        self.btn_quit.setStyleSheet(T.btn_secondary(radius=T.R_LG, pad='0 10px'))
        self.btn_quit.clicked.connect(self.quit_app)

        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(10)
        toggle_row.addWidget(self.btn_toggle, 1)
        toggle_row.addWidget(self.btn_quit)
        cl.addLayout(toggle_row)

        # ========== 状态条 ==========
        status_frame = QFrame()
        status_frame.setObjectName('statusBar')
        status_frame.setStyleSheet(f'''
            QFrame#statusBar {{
                background: {T.BLUE_050};
                border-radius: {T.R_MD}px;
                border: 1px solid {T.BLUE_100};
            }}
        ''')
        sf_lay = QHBoxLayout(status_frame)
        sf_lay.setContentsMargins(14, 7, 14, 7)
        sf_lay.setSpacing(8)

        self.status_dot = StatusDot(T.INK_4, 8)
        sf_lay.addWidget(self.status_dot)

        self.status_label = BodyLabel(tr('已停止'), 9)
        sf_lay.addWidget(self.status_label, 1)

        sf_hint = KeyCap('F6')
        sf_hint.setToolTip(tr('F6 切换翻译'))
        sf_lay.addWidget(sf_hint)

        cl.addWidget(status_frame)

        # ========== 设置面板（叠加层） ==========
        self.settings_panel = SettingsPanel(
            container, on_back=self._hide_settings,
            logo_icon=self.logo_icon_tight,
            reading_page=self.reading_page,
            on_reading_passthrough=self._on_reading_passthrough,
            on_reading_opaque=self._on_reading_opaque)
        self.settings_panel.setGeometry(0, 0, self.width(), self.height())
        self.settings_panel.hide()

    def _show_settings(self):
        # 停止旧动画
        self._stop_anim()
        # 加宽窗口给设置面板足够空间
        self.resize(self._settings_size[0], self._settings_size[1])
        self.settings_panel.setGeometry(0, 0, self.width(), self.height())
        self.settings_panel.show()
        self.settings_panel.raise_()
        self.settings_panel.setFocus()

    def _hide_settings(self):
        # 停止旧动画
        self._stop_anim()
        self.settings_panel.hide()
        # 恢复主窗口尺寸
        self.resize(self._main_size[0], self._main_size[1])

    def _stop_anim(self):
        """停止当前动画并清理"""
        if hasattr(self, '_setting_anim') and self._setting_anim is not None:
            try:
                self._setting_anim.stop()
            except Exception:
                pass
            try:
                self._setting_anim.finished.disconnect()
            except (TypeError, RuntimeError):
                pass
            self._setting_anim = None

    def _on_mode_selected(self, mode_key):
        self.mode = mode_key
        self.card_fullscreen.set_selected(mode_key == 'fullscreen')
        self.card_window.set_selected(mode_key == 'window')

        # 切换显示「重新选框」「重新选窗」按钮和「一句话模式」
        if mode_key == 'region':
            self.btn_reselect_region.show()
            self.btn_reselect_window.hide()
            self.sentence_cb.show()
        elif mode_key == 'window':
            self.btn_reselect_region.hide()
            self.btn_reselect_window.show()
            self.sentence_cb.hide()
        else:
            self.btn_reselect_region.hide()
            self.btn_reselect_window.hide()
            self.sentence_cb.hide()
        # 选取翻译：未选过时立即弹出；已选过时再次点卡片也允许重选
        if mode_key == 'region':
            if not self.region:
                self.pick_region()
        # 应用窗口翻译：未选过时立即弹出
        elif mode_key == 'window' and not self.target_hwnd:
            self.pick_window()

    # ========================================================
    # 翻译用途（视觉小说实时 / 页面翻译点按 / 创意工坊）
    # ========================================================

    def _make_purpose_btn(self, key, label):
        """用途按钮：可选中，选中态是蓝底白字"""
        btn = QPushButton(label)
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(30)
        btn.setFont(T.font(9, bold=True))
        btn.clicked.connect(lambda _=False, k=key: self._on_purpose_selected(k))
        return btn

    def _style_purpose_btn(self, btn, checked, disabled=False):
        if disabled:
            btn.setStyleSheet(
                T.btn_secondary(radius=T.R_MD, pad='0 14px')
                + f'QPushButton:disabled {{ color: {T.INK_4};'
                  f' border: 1px solid {T.LINE}; background: {T.SURFACE_2}; }}')
        elif checked:
            btn.setStyleSheet(T.btn_primary(radius=T.R_MD, pad='0 14px'))
        else:
            btn.setStyleSheet(T.btn_secondary(radius=T.R_MD, pad='0 14px'))

    def _current_purpose(self):
        """当前用途：'vn' | 'page' | 'workshop'（统一走 config.active_purpose）"""
        return active_purpose()

    def _is_realtime(self):
        """视觉小说用途走实时轮询；页面翻译 / 创意工坊都是一次一点按"""
        return self._current_purpose() == 'vn'

    def _refresh_purpose_ui(self):
        workshop = bool(config.get('workshop_mode', False))
        purpose = config.get('translation_purpose', 'page')
        # 创意工坊本身就是点按流程，所以按钮停在「页面翻译」上并置灰
        active = 'page' if workshop else (purpose if purpose in ('vn', 'page') else 'page')
        for key, btn in (('vn', self.btn_purpose_vn), ('page', self.btn_purpose_page)):
            btn.blockSignals(True)
            btn.setChecked(key == active)
            btn.blockSignals(False)
            btn.setEnabled(not workshop)
            self._style_purpose_btn(btn, key == active, disabled=workshop)

    def _on_purpose_selected(self, key):
        if key not in ('vn', 'page'):
            return
        if self.running:
            self.stop_translation()
        # 离开短命用途（页面翻译 / 创意工坊）时，它的缓存立即作废
        old_purpose = active_purpose()
        config['translation_purpose'] = key
        # 选用途等于离开创意工坊
        if config.get('workshop_mode'):
            config['workshop_mode'] = False
            self.workshop_cb.blockSignals(True)
            self.workshop_cb.setChecked(False)
            self.workshop_cb.blockSignals(False)
        if is_ephemeral(old_purpose) and old_purpose != active_purpose():
            flush_session_cache((old_purpose,))
        save_config(config)
        self._refresh_purpose_ui()
        self._set_workshop_option_visible(False)
        # 离开创意工坊后，上一次留下的病毒风险面板不应继续挂在屏幕上
        self.risk_panel.hide_panel()
        self.status_label.setText(
            tr('用途：视觉小说（实时翻译）') if key == 'vn'
            else tr('用途：页面翻译（点按截屏）'))

    def _on_workshop_toggled(self, checked):
        """创意工坊开关：勾选即切用途 + 自动绑定 Steam 窗口"""
        old_purpose = active_purpose()
        config['workshop_mode'] = bool(checked)
        save_config(config)
        # 退出创意工坊时清掉它的短命缓存；进入创意工坊则清掉刚离开的页面缓存
        new_purpose = active_purpose()
        if old_purpose != new_purpose and is_ephemeral(old_purpose):
            flush_session_cache((old_purpose,))
        if checked:
            from shiyi.capture import find_steam_window
            found = find_steam_window()
            if found:
                self.target_hwnd = found[0]
                self._on_mode_selected('window')
                self.status_label.setText(
                    tr('已切到创意工坊，并绑定窗口：{t}', t=found[1]))
            else:
                self.status_label.setText(
                    tr('已切到创意工坊：没找到 Steam 窗口，请先打开创意工坊页面'))
        else:
            self._set_workshop_option_visible(False)
            # 退出创意工坊立即收起病毒风险面板，避免残留旧结果
            self.risk_panel.hide_panel()
            self.status_label.setText(tr('已退出创意工坊用途'))
        self._refresh_purpose_ui()

    def _set_workshop_option_visible(self, on):
        """创意工坊「深度分析」入口的显隐（按钮在译文页底部，不再改变主窗口高度）"""
        on = bool(on) and self._current_purpose() == 'workshop'
        self.reading_page.show_workshop_button(on)

    def _reset_workshop_button(self):
        self._workshop_busy = False
        self.reading_page.set_workshop_busy(False)
        self.btn_workshop_analyze.setText(tr('🔍  AI 深度分析这个 MOD'))

    def _analyze_workshop(self):
        """取 MOD 的创意工坊 ID → Steam 接口拿完整数据 → AI 解读"""
        if self._workshop_busy:
            return
        ai = config.get('ai', {}) or {}
        if not (ai.get('model') or '').strip():
            ret = _show_message_box(
                self, QMessageBox.Question, tr('需要先配置 AI'),
                tr('深度分析要用 AI 模型来解读 MOD 信息。现在去配置吗？'),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if ret == QMessageBox.Yes:
                self.open_ai_setup()
            return

        file_id = self._resolve_workshop_id()
        if not file_id:
            return

        config['workshop_last_id'] = file_id
        try:
            save_config(config)
        except Exception:
            pass

        from shiyi.ui.workshop_dialog import WorkshopAnalyzer

        self._workshop_busy = True
        self.btn_workshop_analyze.setEnabled(False)
        self.btn_workshop_analyze.setText(tr('🔍  正在分析…'))
        self.status_label.setText(tr('正在从 Steam 读取 MOD 信息…'))
        self.analyzer = WorkshopAnalyzer(file_id)
        self.analyzer.stage.connect(self.on_status)
        self.analyzer.done.connect(self._on_workshop_done)
        self.analyzer.failed.connect(self._on_workshop_failed)
        self.analyzer.start()

    def _resolve_workshop_id(self):
        """拿到要分析的物品 ID。

        剪贴板里正好是创意工坊链接时直接用（用户刚复制过，最省事），
        否则弹一次输入框让他粘贴；取不到返回空串。
        """
        from shiyi.workshop import extract_file_id

        try:
            clip = QGuiApplication.clipboard().text() or ''
        except Exception:
            clip = ''
        low = clip.lower()
        if clip and ('filedetails' in low or 'communityfilepage' in low):
            fid = extract_file_id(clip)
            if fid:
                return fid

        from shiyi.ui.workshop_dialog import ask_workshop_link
        last = str(config.get('workshop_last_id') or '')
        return ask_workshop_link(self, initial=last)

    def _on_workshop_done(self, result):
        self._reset_workshop_button()
        if not isinstance(result, dict) or not result.get('ok'):
            err = (result or {}).get('error') if isinstance(result, dict) else ''
            self._on_workshop_failed(err or tr('分析失败'))
            return
        from shiyi.ui.workshop_dialog import WorkshopResultDialog
        try:
            if self.workshop_dialog is not None:
                self.workshop_dialog.close()
        except Exception:
            pass
        self.workshop_dialog = WorkshopResultDialog(result)
        try:
            _center_dialog_on_parent(self.workshop_dialog, self)
        except Exception:
            pass
        self.workshop_dialog.show()
        self.workshop_dialog.raise_()
        self.workshop_dialog.activateWindow()
        self.status_label.setText(tr('分析完成，已打开分析结果'))

    def _on_workshop_failed(self, err):
        self._reset_workshop_button()
        text = str(err or tr('分析失败'))
        self.status_label.setText(tr('分析失败：{err}', err=text[:80]))
        _show_message_box(self, QMessageBox.Warning, tr('分析失败'), text)

    def pick_region(self):
        self.hide()
        self.region_selector = RegionSelector()
        self.region_selector.region_selected.connect(self.on_region_selected)
        self.region_selector.show()

    def on_region_selected(self, x, y, w, h):
        # 选择器给的是逻辑像素，截图 API 需要物理像素
        dpr = self.devicePixelRatioF() or 1.0
        if dpr != 1.0:
            x, y, w, h = int(x * dpr), int(y * dpr), int(w * dpr), int(h * dpr)
        self.region = (x, y, w, h)
        self.show()
        self.activateWindow()
        self.raise_()
        self.status_label.setText(tr('已选区域: {w}×{h}  点击「开始翻译」', w=w, h=h))

    def pick_window(self):
        from shiyi.capture import enum_visible_windows
        windows = enum_visible_windows()
        if not windows:
            _show_message_box(self, QMessageBox.Information, tr('提示'), tr('未找到可用窗口'))
            return
        dlg = WindowPickerDialog(self, windows)
        if dlg.exec() != QDialog.Accepted:
            return
        index = dlg.selected_index()
        if not (0 <= index < len(windows)):
            return
        hwnd, title = windows[index]
        self.target_hwnd = hwnd
        self.status_label.setText(
            tr('已绑定窗口: {title}  点击「开始翻译」', title=title))

    def pick_steam_window(self):
        """自动查找并绑定 Steam 窗口（创意工坊/商店页面）"""
        from shiyi.capture import find_steam_window
        found = find_steam_window()
        if not found:
            _show_message_box(
                self, QMessageBox.Information, tr('未检测到 Steam'),
                tr('请先打开 Steam 客户端并切换到创意工坊页面，再点击此按钮。')
            )
            return
        hwnd, title = found
        self.target_hwnd = hwnd
        self._on_mode_selected('window')
        self.status_label.setText(tr('已绑定 Steam: {t}  点击「开始翻译」', t=title))

    def open_ai_setup(self):
        """弹出 AI Key 填写界面，并预置 DeepSeek"""
        cfg = dict(config.get('ai', {}))
        cfg['base_url'] = 'https://api.deepseek.com/v1'
        cfg['model'] = 'deepseek-chat'
        config['ai'] = cfg
        config['translation_source'] = 'ai'
        self.show()
        self.raise_()
        self.activateWindow()
        # 后台启动时 Windows 会阻止抢前台，用 ALT 键解除前台锁
        try:
            import ctypes
            u = ctypes.windll.user32
            u.keybd_event(0x12, 0, 0, 0)
            u.keybd_event(0x12, 0, 2, 0)
            u.SetForegroundWindow(int(self.winId()))
        except Exception:
            pass
        self._show_settings()
        panel = self.settings_panel
        panel.current_provider = 'ai'
        panel._switch_tab('provider')
        panel._on_provider_clicked('ai')
        QTimer.singleShot(200, panel.focus_ai_key)
        QTimer.singleShot(800, panel.focus_ai_key)
        self.status_label.setText(
            tr('已切到 DeepSeek：把 API Key 粘贴到 Key 输入框，保存后告诉我'))

    def _is_in_drag_area(self, pos):
        """判断点击位置是否在可拖动区域（标题栏）

        可拖动区域：从窗口顶部到标题栏底部（不含设置按钮区域）。
        通过排除可交互控件（按钮、卡片、输入框）来避免误拖动。
        """
        # 获取点击位置的子控件
        child = self.childAt(pos)
        if child is None:
            # 点击在透明区域或 container 边距区，允许拖动
            return True
        # 排除交互控件：按钮、卡片、输入框、复选框、滑块
        from PySide6.QtWidgets import (
            QPushButton, QComboBox, QCheckBox, QSlider, QLineEdit,
            QRadioButton, QScrollArea, QScrollBar
        )
        # 向上查找：可能是嵌套在 QLabel 里的图标等，需要检查父控件
        current = child
        while current is not None and current is not self:
            if isinstance(current, (QPushButton, QComboBox, QCheckBox, QSlider,
                                    QLineEdit, QRadioButton, QScrollArea, QScrollBar)):
                return False
            current = current.parentWidget() if hasattr(current, 'parentWidget') else None
        # 标题栏区域：logo + 标题 + 副标题（QLabel/QFrame）
        # 检查是否在标题栏 Y 范围内（顶部 ~80px 以内，含阴影边距）
        sm = HudFrame.MARGIN
        title_area_bottom = sm + 14 + 48 + 14  # 阴影 + 上边距 + logo高度 + 下间距
        if pos.y() <= title_area_bottom:
            return True
        # 其他非交互区域（如装饰分隔线、空白区）也允许拖动
        # 排除 ModeCard（可点击卡片）
        if isinstance(child, ModeCard):
            return False
        # QLabel 默认允许拖动（标题、副标题、装饰文字）
        from PySide6.QtWidgets import QLabel, QFrame
        if isinstance(child, (QLabel, QFrame)):
            return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._is_in_drag_area(event.position().toPoint()):
            self._drag_pos = event.globalPosition() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._drag_pos is not None:
            self.move((event.globalPosition() - self._drag_pos).toPoint())
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.settings_panel.isVisible():
            self.settings_panel.setGeometry(0, 0, self.width(), self.height())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F6:
            self.toggle_translation()
        elif event.key() == Qt.Key_Escape:
            if self.settings_panel.isVisible():
                self._hide_settings()
            elif self.running:
                self.stop_translation()
        super().keyPressEvent(event)

    def init_tray(self):
        self.tray = QSystemTrayIcon(self.logo_icon, self)
        self.tray.setToolTip(tr('译界 - 实时屏幕翻译'))
        menu = QMenu()
        act_show = QAction(tr('显示设置窗口'), self)
        act_show.triggered.connect(self.restore_from_tray)
        act_toggle = QAction(tr('开始/停止翻译 (F6)'), self)
        act_toggle.triggered.connect(self.toggle_translation)
        act_manual = QAction(tr('使用说明'), self)
        act_manual.triggered.connect(self.open_manual)
        act_quit = QAction(tr('退出'), self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_show)
        menu.addAction(act_toggle)
        menu.addAction(act_manual)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.restore_from_tray)
        self.tray.show()

    def open_manual(self):
        """打开随包使用说明（HTML），找不到时在状态条提示。"""
        from shiyi.__main__ import open_manual as _open_manual
        if _open_manual():
            self.status_label.setText(tr('已打开使用说明'))
        else:
            self.status_label.setText(tr('未找到使用说明文件'))

    def toggle_translation(self):
        config['src_lang'] = self.src_combo.currentText()
        config['dest_lang'] = self.dest_combo.currentText()
        config['translation_source'] = self.settings_panel.current_provider
        save_config(config)

        if self.mode == 'window' and not self.target_hwnd:
            self.pick_window()
            if not self.target_hwnd:
                return
        if self.mode == 'region' and not self.region:
            self.pick_region()
            if not self.region:
                return

        if self.running:
            self.stop_translation()
        else:
            self.start_translation()

    def _ensure_api_key_ready(self):
        """第一次开始翻译时推荐配置 API Key

        返回 True 表示可以继续开始翻译；False 表示用户选择去配置 Key，
        本次先不启动（配好后再点一次开始即可）。

        选过「配置」或「免费」任意一项后写 api_prompt_done，以后不再弹。
        已经填过 Key 的老用户直接静默放行，不打扰。
        """
        if config.get('api_prompt_done', False):
            return True
        if _has_configured_key():
            config['api_prompt_done'] = True
            save_config(config)
            return True

        from shiyi.ui.api_prompt import ask_api_key
        choice = ask_api_key(self)
        config['api_prompt_done'] = True
        save_config(config)

        if choice == 'configure':
            self.open_ai_setup()
            self.status_label.setText(
                tr('把 API Key 粘贴进输入框并保存，然后点「开始翻译」'))
            return False

        # 先用免费翻译：当前引擎没 Key 就切到 MyMemory（有 Key 则保持用户的选择）
        panel = self.settings_panel
        if not _provider_ready(panel.current_provider):
            panel._on_provider_clicked('mymemory')
        self.status_label.setText(
            tr('已用免费翻译 MyMemory 开始，之后可在「设置 → 引擎」里换'))
        return True

    def start_translation(self):
        # 首次翻译：先推荐配置 API Key（选过就不再问）
        if not self._ensure_api_key_ready():
            return
        self.running = True
        self.btn_toggle.setText(tr('⏹  停止翻译'))
        self.btn_toggle.setStyleSheet(T.btn_danger(radius=T.R_LG, pad='0 28px', solid=True))
        self.status_dot.set_color(T.BLUE_600)
        # 新一轮开始：上一轮留下的「深度分析」入口先收起来
        self._set_workshop_option_visible(False)
        realtime = self._is_realtime()
        self.status_label.setText(
            tr('实时翻译中：画面有变化就自动翻译') if realtime
            else tr('点按悬浮球截屏一次，翻译一次'))
        if self.mode == 'fullscreen':
            self.overlay.set_fullscreen()
        # 新一轮点按翻译：清零 API 计数，方便核对「一次点击 = 一组请求」
        api_stats.reset()
        self.reading_page.set_api_calls(0)
        self.reading_page.place()
        self.reading_page.show_page()
        self.risk_panel.hide_panel()
        self._last_overlay_geo = None
        self.hide()
        self.floating_ball.set_busy(False)
        self.floating_ball.show_ball()
        self._last_frame_hash = None
        self._pending_change_frames = 0
        self._dispatch_started_at = None
        self._last_process_ms = 0

        if realtime:
            # 视觉小说：定时轮询画面，变了就翻译
            self._start_realtime()
            self.tray.showMessage(
                tr('译界'), tr('视觉小说实时翻译已开启，画面变化会自动翻译'),
                QSystemTrayIcon.Information, 3000
            )
            return

        self.tray.showMessage(
            tr('译界'), tr('已切换为点按翻译：点悬浮球截屏一次并翻译一次'),
            QSystemTrayIcon.Information, 3000
        )
        # 一次性模式：不启动定时轮询，只有点按悬浮球才触发 worker。
        self._stop_realtime()

    def _start_realtime(self):
        """启动实时轮询（视觉小说用途）"""
        if self.timer is None:
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.check_and_dispatch)
        interval = int(config.get('fullscreen_interval_ms', 350) or 350)
        self.timer.start(max(120, interval))
        # 立刻先跑一轮，不用等第一个 tick
        QTimer.singleShot(250, self.check_and_dispatch)

    def _stop_realtime(self):
        if self.timer is not None:
            try:
                self.timer.stop()
            except Exception:
                pass

    def stop_translation(self):
        self.running = False
        self.btn_toggle.setText(tr('▶  开始翻译'))
        self.btn_toggle.setStyleSheet(T.btn_primary(radius=T.R_LG, pad='0 28px'))
        self.status_dot.set_color(T.INK_4)
        self.status_label.setText(tr('已停止'))
        self._stop_realtime()
        if self.worker and self.worker.isRunning():
            self.worker.abort()
        # 重置去重状态，避免下次启动时误判为"内容无变化"
        if self.worker is not None:
            from shiyi.worker import reset_dedup_state
            reset_dedup_state()
        self.floating_ball.set_busy(False)
        self.reading_page.set_loading(False)
        self.floating_ball.hide_ball()
        self.overlay.hide_overlay()
        # 创意工坊：保留译文页，否则底部的「AI 深度分析」按钮会跟着页面一起消失
        if self._current_purpose() == 'workshop':
            self.reading_page.show_keep()
        else:
            self.reading_page.hide_page()
        self.risk_panel.hide_panel()
        self.show()
        self.activateWindow()
        self.raise_()
        # 创意工坊用途：翻译结束后多出「AI 深度分析」入口
        self._set_workshop_option_visible(self._current_purpose() == 'workshop')

    def dispatch_worker(self, single_shot=None):
        from shiyi.worker import TranslationWorker
        if self.worker and self.worker.isRunning():
            return
        provider = self.settings_panel.current_provider
        src = self.src_combo.currentText()
        dest = self.dest_combo.currentText()
        if single_shot is None:
            # 视觉小说（实时）要允许连续帧确认；点按模式一帧定生死
            single_shot = not self._is_realtime()
        self.worker = TranslationWorker(
            src, dest, mode=self.mode,
            target_hwnd=self.target_hwnd,
            region=self.region, provider=provider,
            single_shot=single_shot
        )
        self.worker.result_ready.connect(self.on_result_ready)
        self.worker.batch_start.connect(self.on_batch_start)
        self.worker.batch_done.connect(self.on_batch_done)
        self.worker.finished_status.connect(self.on_status)
        self.worker.finished_error.connect(self.on_error)
        self.worker.overlay_geometry.connect(self.on_overlay_geometry)
        self.worker.progress.connect(self.on_progress)
        self.worker.risk_ready.connect(self.on_risk_ready)
        self.worker.start()

    def on_overlay_geometry(self, x, y, w, h):
        self._last_overlay_geo = (x, y, w, h)
        self.overlay.set_geometry(x, y, w, h)

    def on_risk_ready(self, report):
        if not config.get('risk_panel', True):
            return
        if self.mode == 'region':
            self.risk_panel.hide_panel()
            return
        self.risk_panel.set_report(report)
        geo = self._last_overlay_geo
        if geo is None and self.mode == 'window' and self.target_hwnd:
            # 规则报告会先于第一次覆盖层几何发出，窗口模式下用目标窗口兜底定位
            try:
                from shiyi.capture import get_window_rect
                geo = get_window_rect(self.target_hwnd)
            except Exception:
                geo = None
        if geo is None:
            screen = QGuiApplication.primaryScreen().geometry()
            geo = (0, 0, screen.width(), screen.height())
        self.risk_panel.place(*geo)

    def on_batch_start(self, count):
        self.overlay.begin_batch(count)

    def on_result_ready(self, box, translated):
        # 不再逐条贴回原文位置，统一汇总到左侧阅读页
        self.reading_page.add(translated)

    def on_ball_clicked(self):
        """悬浮球单击：只处理当前这一张截图。"""
        self.capture_once()

    def _ball_stop(self):
        """悬浮球右键「停止翻译」。"""
        if self.running:
            self.stop_translation()

    def _toggle_reading_passthrough(self):
        """悬浮球右键切换译文页鼠标穿透。"""
        cb = getattr(self.settings_panel, 'reading_passthrough_cb', None)
        if cb is not None:
            cb.setChecked(not cb.isChecked())
        else:
            self.reading_page.set_passthrough(not self.reading_page.is_passthrough())

    def _on_reading_passthrough(self, checked):
        """设置页 / 悬浮球菜单统一入口：切换译文页是否拦截鼠标。"""
        self.reading_page.set_passthrough(checked)
        state = tr('鼠标穿透（不挡 Steam）') if checked else tr('可交互（可选中/滚动译文）')
        self.status_label.setText(tr('译文页：{state}', state=state))

    def _toggle_reading_opaque(self):
        """悬浮球右键切换译文页背景（深蓝实底 / 半透明）。"""
        cb = getattr(self.settings_panel, 'reading_opaque_cb', None)
        if cb is not None:
            cb.setChecked(not cb.isChecked())
        else:
            self.reading_page.set_opaque(not self.reading_page.is_opaque())

    def _on_reading_opaque(self, checked):
        """设置页 / 悬浮球菜单统一入口：切换译文页背景不透明度。"""
        self.reading_page.set_opaque(checked)
        state = tr('深蓝实底') if checked else tr('深蓝半透明')
        self.status_label.setText(tr('译文页：{state}', state=state))

    def _reading_bring_front(self):
        """悬浮球右键：强制把译文页显示并置前，便于定位。"""
        self.reading_page.bring_to_front()
        self.status_label.setText(tr('译文页已显示并置前'))

    def _toggle_reading_collapse(self):
        """悬浮球右键：译文汇总展开 / 收起（等价于点左侧箭头）。"""
        self.reading_page.toggle_collapsed()
        state = tr('收起') if self.reading_page.is_collapsed() else tr('展开')
        self.status_label.setText(tr('译文页已{state}', state=state))

    def _toggle_risk_collapse(self):
        """悬浮球右键：病毒风险展开 / 收起（等价于点左侧箭头）。"""
        self.risk_panel.toggle_collapsed()
        state = tr('收起') if self.risk_panel.is_collapsed() else tr('展开')
        self.status_label.setText(tr('风险面板已{state}', state=state))

    def capture_once(self):
        if not self.running:
            return
        if self.worker and self.worker.isRunning():
            return

        from shiyi.capture import get_window_rect
        from shiyi.worker import prepare_single_capture

        # 校验当前目标区域；worker 内部会自己抓这一帧，这里不再额外截图。
        try:
            if self.mode == 'window' and self.target_hwnd:
                x, y, w, h = get_window_rect(self.target_hwnd)
                if w <= 0 or h <= 0:
                    self.status_label.setText(tr('目标窗口不可用'))
                    return
            elif self.mode == 'region' and self.region:
                x, y, w, h = self.region
                if w <= 0 or h <= 0:
                    self.status_label.setText(tr('选取区域不可用'))
                    return
        except Exception as exc:
            self.status_label.setText(tr('截屏目标无效: {err}', err=str(exc)[:80]))
            return

        # 清掉跨帧状态，保证本次按整张截图做 OCR，不复用上一帧脏区域。
        prepare_single_capture()
        self.floating_ball.set_busy(True)
        self.reading_page.set_loading(True)
        self.status_label.setText(tr('正在翻译本次截图…'))
        import time
        self._dispatch_started_at = time.time()
        # 手动点按永远按单帧处理（实时模式下也一样，否则连续帧确认会把这一帧滤掉）
        self.dispatch_worker(single_shot=True)
        # 线程未能启动（极端情况）时不要让悬浮球永远停在 busy。
        if not (self.worker and self.worker.isRunning()):
            self.floating_ball.set_busy(False)
            self.reading_page.set_loading(False)
            self.status_label.setText(tr('翻译线程启动失败，请重试'))

    def check_and_dispatch(self):
        if not self.running:
            return
        if self.worker and self.worker.isRunning():
            return
        from shiyi.capture import (
            get_window_rect, capture_region, capture_fullscreen,
            frame_hash, frame_hash_distance,
        )
        try:
            if self.mode == 'window' and self.target_hwnd:
                x, y, w, h = get_window_rect(self.target_hwnd)
                if w <= 0 or h <= 0:
                    return
                # 窗口模式直接由 worker 用 PrintWindow 抓窗口，无需在这里截屏
                img = None
            elif self.mode == 'region' and self.region:
                x, y, w, h = self.region
                img = capture_region(x, y, w, h)
            else:
                img = capture_fullscreen()
        except Exception:
            return

        # 字幕场景（选区/窗口）：跳过画面变化检测，直接触发
        # 字幕每几秒变化一次，等2帧确认会延迟，且 OCR 本身就快（区域小）
        is_subtitle_mode = self.mode in ('region', 'window')

        if not is_subtitle_mode and config.get('frame_hash', True):
            # 全屏模式：保留画面变化检测，避免鼠标/时钟微小变化触发
            cur_hash = frame_hash(img)
            if self._last_frame_hash is not None:
                dist = frame_hash_distance(cur_hash, self._last_frame_hash)
                # 画面变化阈值从 config 读取（值越小越敏感）
                frame_thresh = int(config.get('frame_hash_threshold', 4))
                if dist < frame_thresh:
                    self._pending_change_frames = 0
                    return
                # 帧确认数从 config 读取
                confirm_frames = int(config.get('frame_confirm_frames', 2))
                self._pending_change_frames += 1
                if self._pending_change_frames < confirm_frames:
                    self._last_frame_hash = cur_hash
                    return
            self._last_frame_hash = cur_hash
            self._pending_change_frames = 0

        # 记录开始时间，用于动态间隔调整
        import time
        self._dispatch_started_at = time.time()
        self.dispatch_worker()

    def _update_interval(self, process_ms):
        """根据单次处理耗时动态调整下一次 timer 间隔"""
        if not config.get('dyn_interval', True):
            return
        # 字幕场景：激进区间 100ms ~ 1000ms（字幕一出现就翻译）
        # 全屏场景：保守区间 150ms ~ 2000ms
        is_subtitle_mode = self.mode in ('region', 'window')
        if is_subtitle_mode:
            min_int, max_int = 100, 1000
            target = max(min_int, min(max_int, int(process_ms * 0.15 + 100)))
        else:
            min_int, max_int = 150, 2000
            target = max(min_int, min(max_int, int(process_ms * 0.25 + 200)))
        if hasattr(self, 'timer') and self.timer is not None:
            try:
                self.timer.setInterval(target)
            except Exception:
                pass

    def on_batch_done(self):
        self.overlay.finish_batch()
        self.floating_ball.set_busy(False)
        self.reading_page.set_loading(False)
        self.reading_page.set_api_calls(api_stats.snapshot()['requests'])
        # 计算本次处理耗时，用于实时模式的动态间隔
        import time
        if getattr(self, '_dispatch_started_at', None) is not None:
            process_ms = (time.time() - self._dispatch_started_at) * 1000
            self._last_process_ms = process_ms

        if self.running and self._is_realtime():
            # 实时模式：按本轮耗时调整下一次轮询间隔，继续等定时器触发
            self._update_interval(self._last_process_ms)
            self.status_label.setText(tr('实时翻译中：画面有变化就自动翻译'))
            return

        self.status_label.setText(tr('本次截图已完成，点按悬浮球可再截一次'))
        # 创意工坊：翻译结束后多出「AI 深度分析」入口
        if self._current_purpose() == 'workshop':
            self._set_workshop_option_visible(True)

    def on_progress(self, done, total):
        if self.running and total > 0:
            pct = int(done * 100 / total)
            self.status_label.setText(tr('翻译进度 {done}/{total} ({pct}%)', done=done, total=total, pct=pct))

    def on_status(self, msg):
        self.status_label.setText(msg)

    def on_error(self, err):
        self.floating_ball.set_busy(False)
        self.reading_page.set_loading(False)
        self.reading_page.set_api_calls(api_stats.snapshot()['requests'])
        self.status_label.setText(tr('错误: {err}', err=err))

    def minimize_to_tray(self):
        self.hide()
        self.tray.showMessage(tr('译界'), tr('已最小化到托盘'),
                              QSystemTrayIcon.Information, 2000)

    def quit_app(self):
        """一键完全退出：停翻译 → 存配置 → 移除托盘图标 → 关窗口 → 结束进程。

        与 closeEvent 的区别：不依赖「最后一个窗口关闭」这个条件，
        显式调用 QApplication.quit()，并用定时器兜底强制结束，
        避免托盘图标消失后进程还挂在后台。
        """
        try:
            if self.running:
                self.stop_translation()
            if self.worker and self.worker.isRunning():
                self.worker.wait(2500)
        except Exception:
            pass

        try:
            save_config(config)
        except Exception:
            pass

        # 关闭时清理：页面翻译 / 创意工坊的短命缓存立即作废并把 WAL 落盘
        try:
            flush_on_exit()
        except Exception:
            pass

        # 托盘图标必须显式移除，否则会残留在通知区域
        try:
            self.tray.hide()
            self.tray.setVisible(False)
        except Exception:
            pass

        for w in (getattr(self, 'overlay', None),
                  getattr(self, 'reading_page', None),
                  getattr(self, 'risk_panel', None),
                  getattr(self, 'floating_ball', None),
                  getattr(self, 'settings_panel', None),
                  self):
            if w is None:
                continue
            try:
                w.hide()
                w.close()
            except Exception:
                pass

        _shutdown_translate_pool()

        QApplication.quit()

        # 兜底：极少数情况下事件循环被残留窗口/线程拖住，2 秒后硬退出
        if getattr(self, '_hard_quit_fallback', True):
            QTimer.singleShot(2000, lambda: os._exit(0))

    def _available_screen_rects(self):
        """当前所有屏幕的可用区域（已排除任务栏；Qt 逻辑坐标，兼容多屏/DPI）。"""
        rects = []
        try:
            screens = QGuiApplication.screens()
        except Exception:
            screens = []
        for screen in screens:
            try:
                rect = screen.availableGeometry()
                if rect.width() > 0 and rect.height() > 0:
                    rects.append(rect)
            except Exception:
                pass
        return rects

    def _center_on_screen(self):
        """首次显示时把主窗口居中到主屏可用区域，避免 Windows 默认位置落到屏外/压住任务栏。"""
        rects = self._available_screen_rects()
        if not rects:
            return
        # 隐藏状态下 QWidget 还是默认 640x480，先按布局收敛到实际尺寸再居中，
        # 否则 show() 后宽度缩到 560 会让窗口偏右。
        if not self.isVisible():
            self.adjustSize()
        avail = None
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            try:
                avail = primary.availableGeometry()
            except Exception:
                avail = None
        if avail is None or avail.width() <= 0 or avail.height() <= 0:
            avail = rects[0]
        w = min(self.width(), avail.width())
        h = min(self.height(), avail.height())
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2,
                  avail.y() + (avail.height() - h) // 2)

    def _ensure_on_screen(self):
        """窗口完全落在某块屏幕可用区域时保持用户拖动的位置；否则夹回屏幕内。"""
        rects = self._available_screen_rects()
        if not rects:
            return
        geo = self.frameGeometry()
        best = None
        best_area = -1
        for avail in rects:
            if avail.contains(geo):
                return
            inter = avail.intersected(geo)
            area = inter.width() * inter.height() if not inter.isEmpty() else 0
            if area > best_area:
                best_area = area
                best = avail
        avail = best or rects[0]
        w = min(self.width(), avail.width())
        h = min(self.height(), avail.height())
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        max_x = max(avail.left(), avail.right() - w + 1)
        max_y = max(avail.top(), avail.bottom() - h + 1)
        x = min(max(self.x(), avail.left()), max_x)
        y = min(max(self.y(), avail.top()), max_y)
        self.move(x, y)

    def restore_from_tray(self, reason=None):
        # 托盘点击 / 悬浮球 / 二次启动唤起都走这里：先恢复普通态并校正位置，再置前
        self.showNormal()
        self._ensure_on_screen()
        bring_widget_to_front(self)

    def closeEvent(self, event):
        self.stop_translation()
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        save_config(config)
        # 关闭时清理短命缓存（页面翻译 / 创意工坊）
        try:
            flush_on_exit()
        except Exception:
            pass
        self.tray.hide()
        self.overlay.close()
        self.reading_page.close()
        self.floating_ball.close()
        _shutdown_translate_pool()
        event.accept()
