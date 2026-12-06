"""屏幕侧边的病毒 MOD 风险面板"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QHBoxLayout, QWidget

from shiyi.capture import make_click_through, exclude_from_capture
from shiyi.risk import LEVEL_DANGER, LEVEL_CAUTION, LEVEL_SAFE, LEVEL_UNKNOWN
from shiyi.ui import theme as T
from shiyi.ui.collapse import CollapseHandle
from shiyi.ui.widgets import HudPanel

_COLORS = {
    LEVEL_SAFE: T.OK,
    LEVEL_CAUTION: T.WARN,
    LEVEL_DANGER: T.DANGER,
    LEVEL_UNKNOWN: T.HUD_MUTED,
}


class RiskPanel(QWidget):
    """固定在屏幕右侧的风险提示卡片（点击穿透、不进截图）"""

    WIDTH = 268

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFixedWidth(self.WIDTH)
        self._built = False
        self._has_report = False
        self._last_geo = None
        self._build()
        # 左侧折叠条：与译文汇总同一套外观与交互，默认展开（有结果就直接显示）
        self._collapse = CollapseHandle(
            self, 'risk_collapsed', accent=T.DANGER, slot=1, label='风险')
        self.hide()

    # ---------------- UI ----------------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = HudPanel('riskCard', radius=T.R_LG)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        accent = QFrame()
        accent.setFixedSize(3, 14)
        accent.setStyleSheet(
            f'background: {T.HUD_ACCENT}; border-radius: 2px;')
        title_row.addWidget(accent)
        self.title_lbl = QLabel('⚠  病毒风险')
        self.title_lbl.setFont(T.font(10, bold=True))
        self.title_lbl.setStyleSheet(T.text(T.WHITE))
        title_row.addWidget(self.title_lbl)
        title_row.addStretch()
        lay.addLayout(title_row)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.score_lbl = QLabel('—')
        self.score_lbl.setFont(T.font(26, bold=True, mono=True))
        self.score_lbl.setStyleSheet(T.text(T.HUD_MUTED))
        row.addWidget(self.score_lbl)

        self.level_lbl = QLabel('待分析')
        self.level_lbl.setFont(T.font(11, bold=True))
        self.level_lbl.setStyleSheet(T.text(T.HUD_MUTED))
        self.level_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row.addWidget(self.level_lbl, 1)
        lay.addLayout(row)

        self.metrics_lbl = QLabel('')
        self.metrics_lbl.setFont(T.font(9, mono=True))
        self.metrics_lbl.setStyleSheet(T.text(T.HUD_MUTED))
        self.metrics_lbl.setWordWrap(True)
        lay.addWidget(self.metrics_lbl)

        self.closed_lbl = QLabel('')
        self.closed_lbl.setFont(T.font(9, bold=True))
        self.closed_lbl.setStyleSheet(T.text(T.DANGER))
        self.closed_lbl.setWordWrap(True)
        lay.addWidget(self.closed_lbl)

        self.reasons_lbl = QLabel('')
        self.reasons_lbl.setFont(T.font(8))
        self.reasons_lbl.setStyleSheet(T.text(T.HUD_TEXT))
        self.reasons_lbl.setWordWrap(True)
        self.reasons_lbl.setTextFormat(Qt.PlainText)
        lay.addWidget(self.reasons_lbl)

        self.source_lbl = QLabel('')
        self.source_lbl.setFont(T.font(7))
        self.source_lbl.setStyleSheet(T.text(T.HUD_DIM))
        lay.addWidget(self.source_lbl)

        self._built = True

    # ---------------- 数据 ----------------
    def set_report(self, report):
        if report is None:
            return
        color = _COLORS.get(report.level, _COLORS[LEVEL_UNKNOWN])
        self.score_lbl.setText('—' if report.level == LEVEL_UNKNOWN else str(report.score))
        self.score_lbl.setStyleSheet(T.text(color))
        self.level_lbl.setText(report.level_name)
        self.level_lbl.setStyleSheet(T.text(color))

        parts = []
        if report.comments is not None:
            parts.append(f'评论 {report.comments}')
        if report.subs is not None:
            parts.append(f'订阅 {report.subs}')
        elif report.favorites is not None:
            parts.append(f'收藏 {report.favorites}')
        if report.ratio is not None:
            parts.append(f'比值 {report.ratio:.2f}')
        self.metrics_lbl.setText('  ·  '.join(parts) if parts else '未识别到评论/订阅数据')
        self.metrics_lbl.setVisible(bool(parts))

        if report.comments_closed:
            self.closed_lbl.setText('评论区：已关闭  ⚠')
            self.closed_lbl.setStyleSheet(T.text(T.DANGER))
            self.closed_lbl.show()
        elif report.comments is not None:
            self.closed_lbl.setText('评论区：可评论')
            self.closed_lbl.setStyleSheet(T.text(T.OK))
            self.closed_lbl.show()
        else:
            self.closed_lbl.hide()

        reasons = (report.reasons or [])[:4]
        self.reasons_lbl.setText('\n'.join('•  ' + r for r in reasons))
        self.reasons_lbl.setVisible(bool(reasons))

        src = {'rule': '规则判定', 'ai': 'DeepSeek 复核',
               'rule+ai': '规则 + DeepSeek 复核'}.get(report.source, '')
        self.source_lbl.setText(src)
        self.source_lbl.setVisible(bool(src))

        self.layout().activate()
        self.adjustSize()

        self._has_report = True
        self._sync_tab()
        if self._collapse.is_expanded():
            self._show_content()

    def _show_content(self):
        """展开状态才真正把卡片摆出来。"""
        if not self._has_report:
            return
        if self._last_geo is not None:
            self._apply_place(*self._last_geo)
        else:
            geo = QGuiApplication.primaryScreen().geometry()
            self._apply_place(0, 0, geo.width(), geo.height())
        self.show()
        self.raise_()
        make_click_through(self)
        exclude_from_capture(self)
        self._collapse.reposition()

    def _sync_tab(self):
        """箭头是否可见 / 是否高亮（收起且已有报告就亮琥珀色提示）。"""
        if not self._has_report:
            self._collapse.hide_tab()
            return
        self._collapse.show_tab(attention=self._has_report)

    # ---------------- 折叠 ----------------
    def is_collapsed(self):
        return self._collapse.is_collapsed()

    def set_collapsed(self, collapsed, save=True):
        self._collapse.set_expanded(not collapsed, save=save)

    def toggle_collapsed(self):
        self._collapse.toggle()

    def on_collapse_changed(self, expanded):
        if expanded:
            self._show_content()
        else:
            self.hide()
        self._sync_tab()

    def place(self, x, y, w, h):
        """把面板贴到屏幕右侧，纵向靠近目标窗口顶部"""
        self._last_geo = (x, y, w, h)
        if self._collapse.is_expanded():
            self._apply_place(x, y, w, h)

    def _apply_place(self, x, y, w, h):
        try:
            screen = QGuiApplication.primaryScreen()
            geo = screen.availableGeometry()
            dpr = float(screen.devicePixelRatio()) or 1.0
            screen_w = int(geo.width())
            screen_h = int(geo.height())
            win_top = int(y / dpr)
            panel_h = self.sizeHint().height()
            px = screen_w - self.WIDTH - 18
            py = win_top + 96
            py = max(8, min(py, screen_h - panel_h - 8))
            self.setGeometry(int(px), int(py), self.WIDTH, panel_h)
            self._collapse.reposition()
        except Exception:
            pass

    def hide_panel(self):
        self.hide()
        self._collapse.hide_tab()

    def closeEvent(self, event):
        self._collapse.tab.close()
        super().closeEvent(event)
