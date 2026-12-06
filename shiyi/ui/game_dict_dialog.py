"""游戏术语词典编辑窗口"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QLabel, QVBoxLayout, QPushButton, QGroupBox,
                             QFormLayout, QLineEdit, QTextEdit, QHBoxLayout,
                             QMessageBox)

from shiyi.config import game_dict, save_game_dict
from shiyi.i18n import tr
from shiyi.ui import theme as T


class GameDictDialog(QWidget):
    """游戏术语词典编辑"""

    dict_changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('游戏术语词典'))
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Window)
        self.setFixedSize(520, 520)
        self.setStyleSheet(
            f'QWidget {{ background: {T.SURFACE}; }}' + T.scrollbar_qss())
        self._init_ui()
        self._load_dict()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hint = QLabel(tr('添加游戏中的固定术语，翻译时会自动替换：'))
        hint.setStyleSheet(T.text(T.INK_3))
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # 输入区
        input_group = QGroupBox(tr('添加新术语'))
        input_group.setStyleSheet(f'''
            QGroupBox {{
                border: 1px solid {T.LINE}; border-radius: {T.R_LG}px;
                margin-top: 10px; padding: 16px 14px 14px 14px;
                background: {T.WHITE};
                color: {T.INK_2};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin; left: 12px; padding: 0 6px;
                color: {T.BLUE_700}; font-weight: bold;
            }}
        ''')
        form = QFormLayout(input_group)
        form.setSpacing(8)

        self.en_input = QLineEdit()
        self.en_input.setPlaceholderText(tr('英文术语，如 Headshot'))
        self._style_line(self.en_input)
        form.addRow(tr('英文：'), self.en_input)

        self.zh_input = QLineEdit()
        self.zh_input.setPlaceholderText(tr('中文译名，如 爆头'))
        self._style_line(self.zh_input)
        form.addRow(tr('中文：'), self.zh_input)

        btn_add = QPushButton(tr('添加'))
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.setStyleSheet(T.btn_primary(radius=T.R_SM, pad='6px 18px'))
        btn_add.setFixedWidth(132)
        btn_add.clicked.connect(self._add_term)
        add_row = QHBoxLayout()
        add_row.addWidget(btn_add)
        add_row.addStretch()
        form.addRow(add_row)

        layout.addWidget(input_group)

        # 词典列表
        list_label = QLabel(tr('当前词典：'))
        list_label.setStyleSheet(T.text(T.INK, bold=True))
        layout.addWidget(list_label)

        self.list_text = QTextEdit()
        self.list_text.setReadOnly(True)
        self.list_text.setPlaceholderText(tr('（暂无术语）'))
        self.list_text.setStyleSheet(f'''
            QTextEdit {{
                border: 1px solid {T.LINE}; border-radius: {T.R_MD}px;
                padding: 10px; background: {T.WHITE};
                color: {T.INK_2}; font-family: {T.FONT_MONO};
                selection-background-color: {T.BLUE_100};
            }}
            QTextEdit:focus {{ border-color: {T.BLUE_600}; }}
        ''')
        layout.addWidget(self.list_text, 1)

        # 底部按钮
        bottom = QHBoxLayout()
        btn_clear = QPushButton(tr('清空词典'))
        btn_clear.setCursor(Qt.PointingHandCursor)
        btn_clear.setStyleSheet(T.btn_danger(radius=T.R_SM, pad='6px 14px'))
        btn_clear.clicked.connect(self._clear_dict)
        btn_close = QPushButton(tr('关闭'))
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setStyleSheet(T.btn_secondary(radius=T.R_SM, pad='6px 18px'))
        btn_close.clicked.connect(self.close)
        bottom.addWidget(btn_clear)
        bottom.addStretch()
        bottom.addWidget(btn_close)
        layout.addLayout(bottom)

    def _style_line(self, line):
        line.setStyleSheet(T.input_qss(radius=T.R_SM, pad='6px 10px'))

    def _load_dict(self):
        self._refresh_list()

    def _refresh_list(self):
        lines = []
        for en, zh in sorted(game_dict.items()):
            lines.append(f'{en} → {zh}')
        self.list_text.setPlainText('\n'.join(lines))

    def _add_term(self):
        en = self.en_input.text().strip()
        zh = self.zh_input.text().strip()
        if not en or not zh:
            QMessageBox.warning(self, tr('提示'), tr('请填写英文和中文术语'))
            return
        if en in game_dict:
            ret = QMessageBox.question(
                self, tr('确认'), tr('术语 "{en}" 已存在，是否覆盖？', en=en),
                QMessageBox.Yes | QMessageBox.No
            )
            if ret != QMessageBox.Yes:
                return
        game_dict[en] = zh
        save_game_dict(game_dict)
        self._refresh_list()
        self.en_input.clear()
        self.zh_input.clear()
        self.dict_changed.emit(game_dict)

    def _clear_dict(self):
        if not game_dict:
            return
        ret = QMessageBox.question(
            self, tr('确认'), tr('确定清空所有术语？'),
            QMessageBox.Yes | QMessageBox.No
        )
        if ret == QMessageBox.Yes:
            game_dict.clear()
            save_game_dict(game_dict)
            self._refresh_list()
            self.dict_changed.emit(game_dict)
