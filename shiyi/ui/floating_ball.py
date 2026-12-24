"""可拖动悬浮球：点按一次 = 截屏一次 + 翻译一次。"""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget, QApplication, QMenu

from shiyi.capture import exclude_from_capture
from shiyi.ui import theme as T
from shiyi.ui.widgets import Spinner


class FloatingBall(QWidget):
    """圆形悬浮按钮，拖动移动，单击触发一次性截屏翻译。"""

    clicked = Signal()
    restore_requested = Signal()
    stop_requested = Signal()
    quit_requested = Signal()
    passthrough_toggle_requested = Signal()
    opaque_toggle_requested = Signal()
    front_requested = Signal()
    reading_collapse_requested = Signal()
    risk_collapse_requested = Signal()
    SIZE = 58

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setToolTip('点按：截屏一次并翻译一次\n拖动：移动位置\n右键：更多操作')
        self._press_pos = None
        self._dragged = False
        self._busy = False
        # 忙碌时显示自绘平滑旋转环（不再切换 ◐◓◑◒ 字形）。
        # label 仍保留字符状态，供旧自检与无障碍读取。
        self._spin_frames = ['◐', '◓', '◑', '◒']
        self._spin_index = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._on_spin)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel('译')
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setFont(QFont('Microsoft YaHei', 17, QFont.Bold))
        self.label.setStyleSheet(self._style(T.BLUE_600))
        lay.addWidget(self.label)
        sp = 28
        self._spinner = Spinner(
            self.label, diameter=sp, line_width=2.8,
            color=T.WHITE, track_color=QColor(255, 255, 255, 46))
        self._spinner.move((self.SIZE - sp) // 2, (self.SIZE - sp) // 2)
        self._spinner.hide()

    def _style(self, color=T.BLUE_600, busy=False):
        if busy:
            return f'''
                QLabel {{
                    color: transparent;
                    background: qradialgradient(cx:0.38, cy:0.30, radius:0.88,
                        fx:0.38, fy:0.30,
                        stop:0 {T.BLUE_500}, stop:0.55 {T.BLUE_700},
                        stop:1 {T.BLUE_800});
                    border: 2px solid rgba(56, 214, 255, 205);
                    border-radius: {self.SIZE // 2}px;
                }}
            '''
        return f'''
            QLabel {{
                color: {T.WHITE};
                background-color: {color};
                border: 2px solid rgba({T.WHITE_RGB}, 210);
                border-radius: {self.SIZE // 2}px;
            }}
        '''

    def place_default(self):
        screen = QApplication.primaryScreen().availableGeometry()
        x = screen.x() + (screen.width() - self.SIZE) // 2
        y = screen.y() + screen.height() - self.SIZE - 72
        self.move(int(x), int(y))

    def show_ball(self):
        self.place_default()
        self.show()
        self.raise_()
        exclude_from_capture(self)

    def hide_ball(self):
        self.hide()

    def _on_spin(self):
        """转圈下一帧。"""
        if not self._busy:
            return
        self._spin_index = (self._spin_index + 1) % len(self._spin_frames)
        self.label.setText(self._spin_frames[self._spin_index])
        self._spinner.advance(6)

    def set_busy(self, busy):
        self._busy = bool(busy)
        if self._busy:
            self._spin_index = 0
            self.label.setText(self._spin_frames[0])
            self.label.setStyleSheet(self._style(busy=True))
            self._spinner.set_angle(0)
            self._spinner.show()
            self._spinner.raise_()
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
            self.label.setText('译')
            self._spinner.hide()
            self.label.setStyleSheet(self._style(T.BLUE_600))
        self.setToolTip('正在翻译本次截图…' if self._busy else '点按：截屏一次并翻译一次')

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_pos is not None:
            delta = event.globalPosition().toPoint() - self._press_pos
            if delta.manhattanLength() > 6:
                self._dragged = True
                self.move(self.pos() + delta)
                self._press_pos = event.globalPosition().toPoint()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._press_pos is not None:
            if not self._dragged and not self._busy:
                self.clicked.emit()
        self._press_pos = None
        self._dragged = False
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        """右键菜单：不打断翻译也能回到设置 / 停止 / 退出。"""
        menu = QMenu(self)
        menu.setStyleSheet(T.menu_qss())
        act_restore = menu.addAction('回到设置')
        act_stop = menu.addAction('停止翻译')
        menu.addSeparator()
        act_pass = menu.addAction('译文页：切换鼠标穿透 / 可交互')
        act_opaque = menu.addAction('译文页：切换深蓝实底 / 半透明')
        act_front = menu.addAction('译文页：显示并置前')
        act_fold_reading = menu.addAction('译文页：展开 / 收起')
        act_fold_risk = menu.addAction('风险面板：展开 / 收起')
        menu.addSeparator()
        act_quit = menu.addAction('退出译界')
        chosen = menu.exec(event.globalPos())
        if chosen == act_restore:
            self.restore_requested.emit()
        elif chosen == act_stop:
            self.stop_requested.emit()
        elif chosen == act_pass:
            self.passthrough_toggle_requested.emit()
        elif chosen == act_opaque:
            self.opaque_toggle_requested.emit()
        elif chosen == act_front:
            self.front_requested.emit()
        elif chosen == act_fold_reading:
            self.reading_collapse_requested.emit()
        elif chosen == act_fold_risk:
            self.risk_collapse_requested.emit()
        elif chosen == act_quit:
            self.quit_requested.emit()
