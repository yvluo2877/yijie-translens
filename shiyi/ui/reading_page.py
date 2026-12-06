"""译文汇总页 - 把全部译文整理成一页，不再逐条贴回原文位置。"""

import sys

from PySide6.QtCore import Qt, QTimer, Signal, QPoint
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame,
    QScrollArea, QSizePolicy, QPushButton
)

from shiyi.capture import exclude_from_capture
from shiyi.config import config, save_config
from shiyi.ui import theme as T
from shiyi.ui.collapse import CollapseHandle, STRIP_W
from shiyi.ui.widgets import HudPanel


class ClearChip(QWidget):
    """译文页标题右侧的「清空」小胶囊。

    译文页默认鼠标穿透（不挡 Steam 操作），面板内的控件收不到点击，
    所以这个按钮做成独立顶层窗口 —— 与左侧折叠箭头同一套思路。
    """

    clicked = Signal()

    W, H = 54, 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('清空译文汇总（正在进行的翻译不受影响）')

        self.btn = QPushButton('清空', self)
        self.btn.setGeometry(0, 0, self.W, self.H)
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setFont(T.font(8, bold=True))
        self.btn.setStyleSheet(f'''
            QPushButton {{
                background: {T.HUD_BG_SOFT};
                border: 1px solid {T.HUD_LINE};
                border-radius: {self.H // 2}px;
                color: {T.HUD_MUTED};
            }}
            QPushButton:hover {{
                border-color: {T.HUD_ACCENT};
                color: {T.HUD_TEXT};
            }}
            QPushButton:pressed {{
                border-color: {T.HUD_ACCENT};
                color: {T.HUD_ACCENT};
            }}
        ''')
        self.btn.clicked.connect(self.clicked.emit)
        self.hide()


class TranslationPage(QWidget):
    """左侧固定阅读页：字号 smaller，内容按批次合并去重后整页展示。"""

    # 创意工坊「AI 深度分析」按钮点击（按钮在本页底部，由主窗口接住）
    workshop_clicked = Signal()

    def __init__(self):
        super().__init__()
        self._passthrough = bool(config.get('reading_passthrough', True))
        # 背景：默认深空蓝半透明（和病毒风险面板同一套观感），可切实底。
        self._opaque = bool(config.get('reading_opaque_background', False))
        self._apply_background()
        self.setWindowFlags(self._window_flags())
        self._items = []
        self._seen = set()
        self._api_calls = 0
        self._loading = False
        self._spin_frames = ['◐', '◓', '◑', '◒']
        self._spin_index = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(140)
        self._spin_timer.timeout.connect(self._on_spin)
        self._build()
        # 左侧折叠条：默认收起，只剩一个 ▶ 箭头
        self._active = False
        self._collapse = CollapseHandle(
            self, 'reading_collapsed', accent=T.BLUE_400, slot=0, label='译文')
        self.hide()

    # ---------- 背景 / 穿透 ----------

    def _window_flags(self):
        """置顶是硬性要求（否则被普通窗口盖住看不见）。

        穿透用 Qt 原生 WindowTransparentForInput：它会由 Qt 自己配上
        WS_EX_LAYERED|WS_EX_TRANSPARENT 并正确管理分层合成。手工 SetWindowLong
        加 LAYERED 会让窗口 alpha 变 0、内容整块不上屏（「译文页不见了」的根因）。
        """
        flags = Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        if self._passthrough:
            flags |= Qt.WindowTransparentForInput
        return flags

    def _apply_background(self):
        """背景色：深空蓝实底 或 深空蓝半透明（与病毒风险面板同一套配色）。

        注意：必须始终保留 WA_TranslucentBackground。Windows 上穿透必需的
        WS_EX_LAYERED 窗口只有走 Qt 的 per-pixel alpha 渲染才正常上屏；
        不透明窗口被强行 layered 会整块不可见（「译文页不见了」的根因）。
        所以「实底」用 alpha=250 的高不透明度实现，视觉上接近实色。
        """
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        if self._opaque:
            card_bg = T.HUD_BG            # rgba(8, 20, 40, 250)
            line = T.HUD_LINE_STRONG
        else:
            card_bg = T.HUD_BG_SOFT       # rgba(10, 24, 46, 205)
            line = T.HUD_LINE
        if hasattr(self, 'card'):
            # 这里必须写成完整的 `border: 1px solid ...`，
            # 漏掉 `border:` 前缀会让整段 QSS 解析失败，背景一并失效（显示成纯黑）。
            self.card.setStyleSheet(f'''
                QFrame#readingCard {{
                    background: {card_bg};
                    border: 1px solid {line};
                    border-radius: {T.R_LG}px;
                }}
            ''')
            self._refresh_hint()

    def _recreate(self):
        """背景属性/窗口标志变化后需要重建原生窗口，重建完再显示回来。"""
        visible = self.isVisible()
        self.setWindowFlags(self._window_flags())
        if visible:
            self.show()
            self.raise_()
            exclude_from_capture(self)
            if hasattr(self, '_clear_chip'):
                QTimer.singleShot(0, self._sync_clear_chip)

    def set_opaque(self, on, save=True):
        """切换译文页背景：深空蓝实底 / 深空蓝半透明。"""
        self._opaque = bool(on)
        self._apply_background()
        self._recreate()
        if save:
            config['reading_opaque_background'] = self._opaque
            save_config(config)

    def is_opaque(self):
        return self._opaque

    def set_passthrough(self, on, save=True):
        """切换鼠标穿透。关掉后可选中/滚动译文，用于复制内容。"""
        self._passthrough = bool(on)
        self._recreate()
        self._refresh_hint()
        if save:
            config['reading_passthrough'] = self._passthrough
            save_config(config)

    def is_passthrough(self):
        return self._passthrough

    # ---------- 界面 ----------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = HudPanel('readingCard', radius=T.R_LG)
        outer.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        accent = QFrame()
        accent.setFixedSize(3, 16)
        accent.setStyleSheet(
            f'background: {T.HUD_ACCENT}; border-radius: 2px;')
        head.addWidget(accent)
        title = QLabel('译文汇总')
        title.setFont(T.font(11, bold=True))
        title.setStyleSheet(T.text(T.WHITE))
        self.count_lbl = QLabel('共 0 段')
        self.count_lbl.setFont(T.font(9, mono=True))
        self.count_lbl.setStyleSheet(T.text(T.HUD_MUTED))
        self.count_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(title)
        head.addStretch(1)
        self.loading_lbl = QLabel('')
        self.loading_lbl.setFont(T.font(9, bold=True))
        self.loading_lbl.setStyleSheet(T.text(T.HUD_WARN))
        self.loading_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self.loading_lbl)
        head.addWidget(self.count_lbl)
        lay.addLayout(head)

        # 清空按钮：独立顶层窗口，面板穿透时依然能点（见 ClearChip 注释）
        self._clear_chip = ClearChip(self)
        self._clear_chip.clicked.connect(self._on_clear_clicked)

        self.hint_lbl = QLabel('')
        self.hint_lbl.setFont(T.font(8))
        self.hint_lbl.setStyleSheet(T.text(T.HUD_DIM))
        self.hint_lbl.setWordWrap(True)
        lay.addWidget(self.hint_lbl)

        # 正文与加载遮罩叠在同一格里，遮罩浮在正文之上
        body = QWidget()
        body.setStyleSheet('background: transparent;')
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self._build_scroll(), 0, 0)
        grid.addWidget(self._build_overlay(), 0, 0)
        lay.addWidget(body, 1)

        # 创意工坊「AI 深度分析」入口：放在译文正下方，翻完页面就地能点，
        # 不用再把主窗口叫回来（主窗口在翻译时是隐藏的）。
        self.btn_workshop = QPushButton('🔍  AI 深度分析这个 MOD')
        self.btn_workshop.setFont(T.font(9, bold=True))
        self.btn_workshop.setCursor(Qt.PointingHandCursor)
        self.btn_workshop.setFixedHeight(34)
        self.btn_workshop.setToolTip(
            '抓取创意工坊页面并交给 AI 解读：这是什么 MOD、依赖、安全性、口碑、使用建议')
        self.btn_workshop.setStyleSheet(T.btn_hud(radius=T.R_MD, pad='0 14px'))
        self.btn_workshop.clicked.connect(self.workshop_clicked.emit)
        self.btn_workshop.hide()
        lay.addWidget(self.btn_workshop)

        self._apply_background()

    # ---------- 创意工坊入口 ----------

    def show_workshop_button(self, on):
        """显隐 AI 深度分析按钮。

        按钮在本页内部，而译文页默认是鼠标穿透的（不挡 Steam），穿透时点不到，
        所以显示按钮的同时把穿透临时关掉。创意工坊是静态页面，不穿透也不影响操作。
        """
        on = bool(on)
        self.btn_workshop.setVisible(on)
        if on and self._passthrough:
            self.set_passthrough(False, save=False)
            self._refresh_hint()

    def set_workshop_busy(self, busy):
        """分析进行中禁用按钮，避免重复触发。"""
        self.btn_workshop.setEnabled(not busy)

    # ---------- 清空按钮 ----------

    def _on_clear_clicked(self):
        """一键清空：译文、去重集合、API 计数一起归零。"""
        if not self._items:
            return
        self.clear()
        self._sync_clear_chip()

    def _sync_clear_chip(self):
        """有内容且面板可见时才露出清空按钮。"""
        show = bool(self._items) and self.isVisible()
        if not show:
            self._clear_chip.hide()
            return
        self._place_clear_chip()
        if not self._clear_chip.isVisible():
            self._clear_chip.show()
            exclude_from_capture(self._clear_chip)
        self._clear_chip.raise_()

    def _place_clear_chip(self):
        """贴在「共 N 段」左侧，垂直居中对齐。"""
        if not self._clear_chip.isVisible():
            return
        anchor = self.count_lbl.mapToGlobal(QPoint(0, 0))
        cx = anchor.x() - self._clear_chip.width() - 8
        cy = anchor.y() + (self.count_lbl.height() - self._clear_chip.height()) // 2
        self._clear_chip.move(cx, cy)

    def _build_scroll(self):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(T.hud_scrollbar_qss())
        self.content = QWidget()
        self.content.setStyleSheet('background: transparent;')
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 4, 2, 0)
        self.content_layout.setSpacing(7)
        self.content_layout.addStretch(1)
        self.scroll.setWidget(self.content)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        return self.scroll

    def _build_overlay(self):
        """加载遮罩：深色底 + 大号转圈，确保不会被游戏画面吞掉。"""
        self.overlay = QFrame()
        self.overlay.setObjectName('loadingOverlay')
        self.overlay.setStyleSheet(f'''
            QFrame#loadingOverlay {{
                background: rgba(4, 12, 26, 232);
                border: 1px solid {T.HUD_LINE};
                border-radius: {T.R_MD}px;
            }}
        ''')
        # 遮罩不拦截鼠标，加载中也能滚动正文
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        v = QVBoxLayout(self.overlay)
        v.setContentsMargins(12, 12, 12, 12)
        v.addStretch(1)
        self.overlay_spin = QLabel('◐')
        self.overlay_spin.setFont(T.font(34, bold=True))
        self.overlay_spin.setStyleSheet(T.text(T.HUD_ACCENT))
        self.overlay_spin.setAlignment(Qt.AlignCenter)
        v.addWidget(self.overlay_spin)
        self.overlay_text = QLabel('正在识别并翻译…')
        self.overlay_text.setFont(T.font(12, bold=True))
        self.overlay_text.setStyleSheet(T.text(T.WHITE))
        self.overlay_text.setAlignment(Qt.AlignCenter)
        v.addWidget(self.overlay_text)
        self.overlay_sub = QLabel('')
        self.overlay_sub.setFont(T.font(9, mono=True))
        self.overlay_sub.setStyleSheet(T.text(T.HUD_MUTED))
        self.overlay_sub.setAlignment(Qt.AlignCenter)
        v.addWidget(self.overlay_sub)
        v.addStretch(1)
        self.overlay.hide()
        return self.overlay

    # ---------- 内容 ----------

    def add(self, text):
        text = str(text or '').strip()
        if not text or text in self._seen:
            return
        self._seen.add(text)
        size = max(9, min(16, int(config.get('reading_font_size', 12))))
        label = QLabel(text)
        label.setFont(T.font(size))
        label.setStyleSheet(T.text(T.HUD_TEXT) + ' padding-bottom: 3px;')
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        insert_at = max(0, self.content_layout.count() - 1)
        self.content_layout.insertWidget(insert_at, label)
        self._items.append(label)
        self._refresh_count()
        self._sync_tab()
        self._sync_clear_chip()

    # ---------- 加载状态 ----------

    def _on_spin(self):
        if not self._loading:
            return
        self._spin_index = (self._spin_index + 1) % len(self._spin_frames)
        frame = self._spin_frames[self._spin_index]
        self.loading_lbl.setText('%s 翻译中' % frame)
        self.overlay_spin.setText(frame)

    def set_loading(self, loading, message=''):
        """翻译进行中显示遮罩转圈，完成/出错时清除。"""
        self._loading = bool(loading)
        if self._loading:
            self._spin_index = 0
            self.loading_lbl.setText('%s 翻译中' % self._spin_frames[0])
            self.overlay_spin.setText(self._spin_frames[0])
            if message:
                self.overlay_text.setText(message)
            self.overlay_sub.setText('已识别 %d 段' % len(self._items) if self._items else '')
            self.overlay.show()
            self.overlay.raise_()
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
            self.loading_lbl.setText('')
            self.overlay.hide()
        self._sync_tab()

    def _refresh_hint(self):
        mode = '深蓝实底' if self._opaque else '深蓝半透明'
        if self._passthrough:
            self.hint_lbl.setText(
                '鼠标穿透中（不挡 Steam）· %s · 悬浮球右键可切回可交互' % mode)
        else:
            self.hint_lbl.setText(
                '可交互：可选中/滚动译文 · %s · 悬浮球右键可切回穿透' % mode)

    def _refresh_count(self):
        self.count_lbl.setText('共 %d 段 · API %d 次' % (len(self._items), self._api_calls))

    def set_api_calls(self, calls):
        """显示本轮翻译的 API 请求次数，便于确认一次点击只触发一组请求。"""
        self._api_calls = max(0, int(calls or 0))
        self._refresh_count()

    def clear(self):
        for label in self._items:
            self.content_layout.removeWidget(label)
            label.setParent(None)
            label.deleteLater()
        self._items = []
        self._seen = set()
        self._api_calls = 0
        self.count_lbl.setText('共 0 段 · API 0 次')
        self.scroll.verticalScrollBar().setValue(0)
        if hasattr(self, '_clear_chip'):
            self._sync_clear_chip()

    def place(self, x=0, y=0, w=0, h=0):
        """固定在屏幕左侧，避开左侧折叠条与右侧风险卡片。"""
        screen = QGuiApplication.primaryScreen().availableGeometry()
        width = int(config.get('reading_panel_width', 560))
        width = min(width, max(320, int(screen.width() * 0.45)))
        height = min(int(screen.height() * 0.82), 900)
        # 给左侧箭头留出位置，卡片贴在箭头右边
        px = screen.x() + STRIP_W + 10
        py = screen.y() + max(14, (screen.height() - height) // 2)
        self.setGeometry(int(px), int(py), int(width), int(height))
        self._collapse.reposition()
        if hasattr(self, '_clear_chip'):
            QTimer.singleShot(0, self._place_clear_chip)

    # ---------- 折叠 ----------

    def is_collapsed(self):
        return self._collapse.is_collapsed()

    def set_collapsed(self, collapsed, save=True):
        """收起 / 展开译文汇总（收起后只剩左侧细长条箭头）。"""
        self._collapse.set_expanded(not collapsed, save=save)

    def toggle_collapsed(self):
        self._collapse.toggle()

    def on_collapse_changed(self, expanded):
        """箭头被点：展开就贴到屏幕左侧显示，收起就藏起内容只留箭头。"""
        if expanded:
            self.place()
            self.show()
            self.raise_()
            exclude_from_capture(self)
        else:
            self.hide()
        self._sync_tab()
        self._sync_clear_chip()

    def _sync_tab(self):
        """箭头是否可见 / 是否高亮（收起时还有内容或正在翻译就亮琥珀色）。"""
        if not self._active:
            self._collapse.hide_tab()
            return
        self._collapse.show_tab(attention=(self._loading or bool(self._items)))

    def show_page(self):
        self.clear()
        self._active = True
        if self._collapse.is_expanded():
            self.place()
            self.show()
            self.raise_()
            exclude_from_capture(self)
        else:
            self.hide()
        self._sync_tab()
        self._sync_clear_chip()

    def show_keep(self):
        """停止翻译后保留本页（不清空内容），用于创意工坊继续点 AI 分析。"""
        self._active = True
        if self._collapse.is_expanded():
            self.place()
            self.show()
            self.raise_()
            exclude_from_capture(self)
        self._sync_tab()
        self._sync_clear_chip()

    def bring_to_front(self):
        """强制显示并提到最前（含 Win32 TOPMOST），用于排查「看不见」。"""
        self._active = True
        self._collapse.set_expanded(True)
        self.place()
        self.show()
        self.raise_()
        if sys.platform == 'win32':
            import ctypes
            SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0040
            ctypes.windll.user32.SetWindowPos(
                int(self.winId()), -1, 0, 0, 0, 0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW)
        exclude_from_capture(self)
        self._sync_tab()
        self._sync_clear_chip()

    def hide_page(self):
        self._active = False
        self.hide()
        self._collapse.hide_tab()
        self._clear_chip.hide()

    def closeEvent(self, event):
        # 箭头与清空按钮都是独立顶层窗口，不随父窗口自动关闭
        self._collapse.tab.close()
        if hasattr(self, '_clear_chip'):
            self._clear_chip.close()
        super().closeEvent(event)
