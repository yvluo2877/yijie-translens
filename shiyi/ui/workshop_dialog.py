"""创意工坊 MOD 深度分析：走 Steam 接口取数据 + AI 解读，以及结果窗口"""

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QScrollArea,
    QFrame, QLineEdit, QDialog,
)

from shiyi.config import config
from shiyi.i18n import tr
from shiyi.ui import theme as T
from shiyi.workshop import (
    SECTIONS, analyze_detail, extract_file_id, fetch_details,
)


class WorkshopAnalyzer(QThread):
    """后台跑：Steam 接口取 MOD 数据 → AI 解读。全程不碰界面，只发信号。"""

    stage = Signal(str)          # 进度文案
    done = Signal(object)        # analyze() 的返回 dict
    failed = Signal(str)

    def __init__(self, file_id, parent=None):
        super().__init__(parent)
        self.file_id = str(file_id or '').strip()

    def run(self):
        try:
            self.stage.emit(tr('正在从 Steam 读取 MOD 信息…'))
            got = fetch_details(self.file_id)
            if not got.get('ok'):
                self.failed.emit(got.get('error') or tr('读取 MOD 信息失败'))
                return
            detail = got.get('detail') or {}

            ai = config.get('ai', {}) or {}
            model = (ai.get('model') or '').strip()
            if not model:
                self.failed.emit(tr('还没有配置 AI 模型，请先在设置里填好 AI 的 Key 和模型'))
                return

            self.stage.emit(tr('AI 正在解读（约 10~30 秒）…'))
            result = analyze_detail(
                detail,
                api_key=(ai.get('api_key') or '').strip(),
                base_url=(ai.get('base_url') or '').strip(),
                model=model,
            )
            if isinstance(result, dict) and result.get('ok'):
                result['detail'] = detail
            self.done.emit(result)
        except Exception as exc:      # 线程里任何异常都要落到 UI，不能静默
            self.failed.emit(tr('分析失败：{err}', err=str(exc)[:140]))


class WorkshopIdDialog(QDialog):
    """让用户粘贴一次创意工坊链接。

    Steam 客户端不暴露地址栏，程序没法自动读到当前页面的 ID，
    所以第一次分析需要用户复制一次链接；之后会记在配置里复用。
    """

    def __init__(self, parent=None, initial=''):
        super().__init__(parent)
        self.file_id = ''
        self._drag_pos = None
        self.setWindowTitle(tr('AI 深度分析'))
        self.setWindowFlags(
            Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(520)
        self._build(initial)
        self._center_on(parent)

    def _build(self, initial):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setObjectName('wsIdCard')
        card.setStyleSheet(f'''
            QFrame#wsIdCard {{
                background: {T.WHITE};
                border: 1px solid {T.LINE};
                border-radius: {T.R_LG}px;
            }}
        ''')
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        badge = QLabel('STEAM')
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
        btn_close.clicked.connect(self.reject)
        head.addWidget(btn_close)
        lay.addLayout(head)

        title = QLabel(tr('粘贴这个 MOD 的创意工坊链接'))
        title.setFont(T.font(15, bold=True))
        title.setStyleSheet(T.text(T.INK))
        lay.addWidget(title)

        desc = QLabel(tr(
            '程序直接从 Steam 读取完整描述、标签和订阅数据，比截图识别准确得多。'))
        desc.setFont(T.font(9))
        desc.setWordWrap(True)
        desc.setStyleSheet(T.text(T.INK_3))
        lay.addWidget(desc)

        self.err = QLabel('')
        self.err.setFont(T.font(8))
        self.err.setFixedHeight(16)
        self.err.setStyleSheet(f'color: {T.DANGER};')

        self.input = QLineEdit(initial or '')
        self.input.setFont(T.font(9))
        self.input.setFixedHeight(38)
        self.input.setPlaceholderText(
            tr('https://steamcommunity.com/sharedfiles/filedetails/?id=…'))
        self.input.textChanged.connect(self._clear_error)
        self.input.setStyleSheet(self._input_qss())
        self.input.returnPressed.connect(self._accept)
        lay.addWidget(self.input)

        lay.addWidget(self.err)

        tip = QLabel(tr(
            '在创意工坊页面右键 →「复制页面网址」，或者直接粘贴物品 ID。'))
        tip.setFont(T.font(8))
        tip.setWordWrap(True)
        tip.setStyleSheet(T.text(T.INK_4))
        lay.addWidget(tip)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        btn_cancel = QPushButton(tr('取消'))
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedHeight(36)
        btn_cancel.setStyleSheet(T.btn_secondary(radius=T.R_MD, pad='0 20px'))
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_cancel)

        btn_ok = QPushButton(tr('开始分析'))
        btn_ok.setCursor(Qt.PointingHandCursor)
        btn_ok.setFixedHeight(36)
        btn_ok.setDefault(True)
        btn_ok.setStyleSheet(T.btn_primary(radius=T.R_MD, pad='0 22px'))
        btn_ok.clicked.connect(self._accept)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    def _input_qss(self, error=False):
        border = T.DANGER if error else T.LINE
        focus = T.DANGER if error else T.BLUE_400
        return (f'QLineEdit {{ background: {T.SURFACE_2}; border: 1px solid {border};'
                f' border-radius: {T.R_MD}px; padding: 0 12px; color: {T.INK}; }}'
                f' QLineEdit:focus {{ border: 1px solid {focus}; }}')

    def _clear_error(self):
        if self.err.text():
            self.err.setText('')
            self.input.setStyleSheet(self._input_qss())

    def _accept(self):
        raw = self.input.text().strip()
        if not raw:
            self._show_error(tr('请先粘贴创意工坊链接或物品 ID'))
            return
        fid = extract_file_id(raw)
        if not fid:
            self._show_error(tr('没认出链接里的 ID，请复制完整链接再试'))
            return
        self.file_id = fid
        self.accept()

    def _show_error(self, text):
        self.err.setText(text)
        self.input.setStyleSheet(self._input_qss(error=True))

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


def ask_workshop_link(parent=None, initial=''):
    """弹一次链接输入框，返回 file_id；取消返回空串。"""
    try:
        dlg = WorkshopIdDialog(parent, initial=initial)
        dlg.exec()
        return dlg.file_id
    except Exception:
        return ''


class WorkshopResultDialog(QWidget):
    """深度分析结果：分节展示，可一键复制全文"""

    def __init__(self, result, parent=None):
        super().__init__(parent)
        self.result = result or {}
        self.setWindowTitle(tr('创意工坊深度分析'))
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Window)
        self.setFixedSize(600, 640)
        self.setStyleSheet(
            f'QWidget {{ background: {T.SURFACE}; }}' + T.scrollbar_qss())
        self._build()

    # ---------- 组装 ----------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        # 顶部：MOD 名称 + 结论徽章
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel(self.result.get('title') or tr('创意工坊页面'))
        title.setFont(T.font(14, bold=True))
        title.setStyleSheet(T.text(T.INK))
        title.setWordWrap(True)
        head.addWidget(title, 1)
        root.addLayout(head)

        meta_bits = [tr('数据来自 Steam 创意工坊接口')]
        subs = self.result.get('subscriptions')
        if isinstance(subs, int) and subs > 0:
            meta_bits.append(tr('订阅 {n}', n=f'{subs:,}'))
        fid = self.result.get('file_id')
        if fid:
            meta_bits.append(f'ID {fid}')
        meta = QLabel(' · '.join(meta_bits))
        meta.setFont(T.font(8))
        meta.setStyleSheet(T.text(T.INK_4))
        root.addWidget(meta)

        # 结论放在最上面：不用滚动就能看到「值不值得装」
        verdict = (self.result.get('verdict') or '').strip()
        if verdict:
            vbox = QLabel(f'结论 · {verdict}')
            vbox.setFont(T.font(10, bold=True))
            vbox.setWordWrap(True)
            vbox.setStyleSheet(
                f'background: {T.BLUE_050}; color: {T.BLUE_800};'
                f' border: 1px solid {T.BLUE_200}; border-radius: {T.R_MD}px;'
                f' padding: 9px 12px;')
            root.addWidget(vbox)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f'background: {T.LINE};')
        root.addWidget(line)

        # 正文滚动区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        body = QWidget()
        body.setStyleSheet('background: transparent;')
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 6, 0)
        body_lay.setSpacing(14)

        for key, heading in SECTIONS:
            if key == 'verdict':
                continue          # 结论已经在顶部单独展示
            if key == 'tips':
                tips = self.result.get('tips') or []
                if tips:
                    body_lay.addWidget(self._block(heading, tips))
            else:
                text = self.result.get(key) or ''
                if text:
                    body_lay.addWidget(self._block(heading, text))

        body_lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # 底部按钮
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_copy = QPushButton(tr('复制全文'))
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.setFixedHeight(34)
        self.btn_copy.setStyleSheet(T.btn_secondary(radius=T.R_MD, pad='0 18px'))
        self.btn_copy.clicked.connect(self._copy_all)
        btns.addWidget(self.btn_copy)

        btn_close = QPushButton(tr('关闭'))
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setFixedHeight(34)
        btn_close.setStyleSheet(T.btn_primary(radius=T.R_MD, pad='0 22px'))
        btn_close.clicked.connect(self.close)
        btns.addWidget(btn_close)
        root.addLayout(btns)

    def _block(self, heading, content):
        """一个小节：标题 + 正文（列表则逐条编号）

        注意：QLabel 继承自 QFrame，若直接用 `QFrame {...}` 选择器，
        卡片里的每个 QLabel 也会被套上边框（右侧会多出一条白条），
        所以这里必须用 objectName 限定，并显式清掉子 QLabel 的边框。
        """
        box = QFrame()
        box.setObjectName('wsSection')
        box.setStyleSheet(
            f'QFrame#wsSection {{ background: {T.WHITE};'
            f' border: 1px solid {T.LINE}; border-radius: {T.R_LG}px; }}'
            f' QFrame#wsSection QLabel {{ background: transparent; border: none; }}')
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 11, 14, 12)
        lay.setSpacing(6)

        h = QLabel(heading)
        h.setFont(T.font(9, bold=True))
        h.setStyleSheet(T.text(T.BLUE_700))
        lay.addWidget(h)

        if isinstance(content, (list, tuple)):
            for i, item in enumerate(content, 1):
                row = QLabel(f'{i}. {item}')
                row.setFont(T.font(9))
                row.setStyleSheet(T.text(T.INK_2))
                row.setWordWrap(True)
                lay.addWidget(row)
        else:
            body = QLabel(content)
            body.setFont(T.font(9))
            body.setStyleSheet(T.text(T.INK_2))
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(body)
        return box

    def _copy_all(self):
        lines = []
        if self.result.get('title'):
            lines.append(self.result['title'])
            lines.append('')
        for key, heading in SECTIONS:
            if key == 'tips':
                tips = self.result.get('tips') or []
                if tips:
                    lines.append(f'【{heading}】')
                    lines.extend(f'{i}. {t}' for i, t in enumerate(tips, 1))
                    lines.append('')
            else:
                text = self.result.get(key) or ''
                if text:
                    lines.append(f'【{heading}】{text}')
                    lines.append('')
        QGuiApplication.clipboard().setText('\n'.join(lines).strip())
        self.btn_copy.setText(tr('已复制'))
