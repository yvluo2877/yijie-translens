"""首次开始翻译时的 API Key 推荐提示

只在「第一次点开始翻译」时弹一次：
- 选「去配置 API Key」→ 跳转到 设置 → 引擎 的 AI Key 输入框
- 选「先用免费翻译」→ 切到 MyMemory 免费引擎直接开翻
两种选择都会写 config['api_prompt_done'] = True，以后不再弹。

样式与主界面一致（蓝白 + 圆角卡片）。对话框是独立顶层窗口，
必须自备不透明底：主窗口带 WA_TranslucentBackground，子窗口若继承
透明渲染，在 Windows DWM 下会显示成黑块。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from shiyi.i18n import tr
from shiyi.ui import theme as T


class ApiKeyPrompt(QDialog):
    """推荐配置 API Key 的提示框。关闭后 self.choice 为 'configure' / 'free'。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.choice = 'free'
        self._drag_pos = None
        self.setWindowTitle(tr('推荐配置 API Key'))
        # 无边框 + 置顶：主窗口置顶，弹窗必须同样置顶才不会被压住
        self.setWindowFlags(
            Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(560)
        self._build()
        self._center_on(parent)

    # ---------------- 组装 ----------------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName('apiPromptCard')
        card.setStyleSheet(f'''
            QFrame#apiPromptCard {{
                background: {T.WHITE};
                border: 1px solid {T.LINE};
                border-radius: {T.R_LG}px;
            }}
        ''')
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)

        # 标题行
        head = QHBoxLayout()
        head.setSpacing(10)
        badge = QLabel('API KEY')
        badge.setFont(T.font(7, bold=True))
        badge.setStyleSheet(
            f'background: {T.BLUE_050}; color: {T.BLUE_700};'
            f' border: 1px solid {T.BLUE_200}; border-radius: 9px;'
            f' padding: 2px 8px;')
        head.addWidget(badge)
        head.addStretch(1)
        btn_close = QPushButton('✕')
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setFixedSize(24, 24)
        btn_close.setStyleSheet(T.btn_icon(radius=13, size=26))
        btn_close.clicked.connect(self._choose_free)
        head.addWidget(btn_close)
        lay.addLayout(head)

        title = QLabel(tr('先配一个翻译 API Key？'))
        title.setFont(T.font(15, bold=True))
        title.setStyleSheet(T.text(T.INK))
        lay.addWidget(title)

        desc = QLabel(tr(
            '译界自带免费引擎，装上就能翻。但免费引擎每天额度有限，'
            '长句容易翻得生硬；配一个 Key 之后质量明显更好。'))
        desc.setFont(T.font(9))
        desc.setWordWrap(True)
        desc.setStyleSheet(T.text(T.INK_3))
        lay.addWidget(desc)

        lay.addWidget(self._option(
            tr('免费引擎 · MyMemory'), tr('免配置'),
            tr('零配置，马上能翻；每天额度有限，长句偏生硬，适合先试效果。'),
            T.SURFACE_2, T.LINE, T.INK_3))
        lay.addWidget(self._option(
            tr('AI / DeepL / 百度 / 有道'), tr('推荐'),
            tr('需要填 Key；视觉小说建议用 AI，能理解上下文、翻得自然。'),
            T.BLUE_050, T.BLUE_200, T.BLUE_700))

        # 按钮行
        btns = QHBoxLayout()
        btns.setSpacing(10)
        hint = QLabel(tr('选过之后不再提示'))
        hint.setFont(T.font(8))
        hint.setStyleSheet(T.text(T.INK_4))
        btns.addWidget(hint)
        btns.addStretch(1)

        btn_free = QPushButton(tr('先用免费翻译'))
        btn_free.setCursor(Qt.PointingHandCursor)
        btn_free.setFixedHeight(36)
        btn_free.setStyleSheet(T.btn_secondary(radius=T.R_MD, pad='0 20px'))
        btn_free.clicked.connect(self._choose_free)
        btns.addWidget(btn_free)

        btn_cfg = QPushButton(tr('去配置 API Key'))
        btn_cfg.setCursor(Qt.PointingHandCursor)
        btn_cfg.setFixedHeight(36)
        btn_cfg.setDefault(True)
        btn_cfg.setStyleSheet(T.btn_primary(radius=T.R_MD, pad='0 22px'))
        btn_cfg.clicked.connect(self._choose_configure)
        btns.addWidget(btn_cfg)
        lay.addLayout(btns)

        foot = QLabel(tr('之后随时可在「设置 → 引擎」里切换，不影响已翻译的内容。'))
        foot.setFont(T.font(8))
        foot.setStyleSheet(T.text(T.INK_4))
        lay.addWidget(foot)

    def _option(self, title, badge_text, desc, bg, border, title_color):
        """一条引擎说明：标题 + 徽章 + 说明"""
        box = QFrame()
        box.setObjectName('apiPromptOption')
        box.setStyleSheet(f'''
            QFrame#apiPromptOption {{
                background: {bg};
                border: 1px solid {border};
                border-radius: {T.R_MD}px;
            }}
        ''')
        v = QVBoxLayout(box)
        v.setContentsMargins(14, 10, 14, 11)
        v.setSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(8)
        t = QLabel(title)
        t.setFont(T.font(10, bold=True))
        t.setStyleSheet(T.text(title_color))
        row.addWidget(t)
        b = QLabel(badge_text)
        b.setFont(T.font(7, bold=True))
        b.setStyleSheet(
            f'color: {title_color}; border: 1px solid {border};'
            f' border-radius: 8px; padding: 1px 6px;')
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        d = QLabel(desc)
        d.setFont(T.font(8))
        d.setWordWrap(True)
        d.setStyleSheet(T.text(T.INK_3))
        v.addWidget(d)
        return box

    # ---------------- 交互 ----------------
    def _choose_configure(self):
        self.choice = 'configure'
        self.accept()

    def _choose_free(self):
        self.choice = 'free'
        self.reject()

    def keyPressEvent(self, event):
        # Esc / 回车都按「先用免费」处理：不打断用户，也不重复打扰
        if event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self._choose_free()
            return
        super().keyPressEvent(event)

    def _center_on(self, parent):
        try:
            self.adjustSize()
            if parent is not None and parent.isVisible():
                geo = parent.frameGeometry()
                self.move(geo.center().x() - self.width() // 2,
                          geo.center().y() - self.height() // 2)
                return
            screen = self.screen()
            if screen is not None:
                g = screen.availableGeometry()
                self.move(g.center().x() - self.width() // 2,
                          g.center().y() - self.height() // 2)
        except Exception:
            pass

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None


def ask_api_key(parent=None):
    """弹一次提示，返回 'configure' / 'free'。任何异常都按 free 处理。"""
    try:
        dlg = ApiKeyPrompt(parent)
        dlg.exec()
        return dlg.choice
    except Exception:
        return 'free'
