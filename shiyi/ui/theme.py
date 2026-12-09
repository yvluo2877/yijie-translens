"""统一视觉系统：蓝白主色 + 简洁科幻风。

约定：
- 界面代码**只**从这里取颜色 / 圆角 / 间距 / 组件样式，不再散落十六进制色值。
- 亮色界面（设置窗口、向导、对话框）用蓝白；叠在游戏画面上的浮层
  （译文页、风险卡片、折叠条、悬浮球、翻译弹层）用深空蓝 HUD 配色，
  保证压在游戏画面上依然看得清。
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from shiyi.config import RES_DIR

# 勾选态的白色对勾（QSS 的 indicator 画不了文字，只能给图）
_CHECK_SVG = os.path.join(RES_DIR, 'assets', 'check_white.svg').replace('\\', '/')

# ============================================================
# 颜色令牌
# ============================================================

WHITE = '#FFFFFF'

# 文字（蓝调墨色，比纯黑更贴合主色）
INK = '#0B1B33'
INK_2 = '#3C5068'
INK_3 = '#7488A3'
INK_4 = '#A3B4C8'

# 线条与底面
LINE = '#DCE6F5'
LINE_SOFT = '#EBF1FA'
SURFACE = '#F5F9FF'
SURFACE_2 = '#EAF2FF'

# 主色蓝
BLUE_900 = '#08254A'
BLUE_800 = '#0B3A78'
BLUE_700 = '#1257B8'
BLUE_600 = '#1A6CF0'      # 主色：按钮、选中、焦点
BLUE_500 = '#3B8BFF'
BLUE_400 = '#6BA8FF'
BLUE_300 = '#9CC6FF'
BLUE_200 = '#C6DFFF'
BLUE_100 = '#E6F0FF'
BLUE_050 = '#F2F7FF'

# 科幻点缀（只用于细线、角标、高光，不大面积铺）
CYAN = '#22D3EE'

# 语义色（风险等级沿用红黄绿语义，不参与蓝白主题）
OK = '#12B886'
WARN = '#F5A623'

# 预设卡片的浅色底（按主色配对的淡背景）
OK_BG = '#EAFBF5'
WARN_BG = '#FFF7EA'
DANGER = '#FF5B5B'
DANGER_DEEP = '#D92D20'

# HUD 浮层（深空蓝玻璃）
HUD_BG = 'rgba(8, 20, 40, 250)'
HUD_BG_SOFT = 'rgba(10, 24, 46, 205)'
HUD_BG_SOLID = '#081428'
HUD_LINE = 'rgba(90, 168, 255, 110)'
HUD_LINE_STRONG = 'rgba(120, 190, 255, 170)'
HUD_TEXT = '#EAF2FF'
HUD_MUTED = '#8FA8C6'
HUD_DIM = '#6C86A6'
HUD_ACCENT = '#38D6FF'
HUD_WARN = '#FFB84D'

# RGB 基元：需要按用户设定动态调 alpha 时用（拼 rgba(...)）
# 业务代码只从这里取色值，不自己写数字（硬约束 #1）。
HUD_BG_RGB = '8, 20, 40'
HUD_LINE_RGB = '120, 190, 255'
WHITE_RGB = '255, 255, 255'

# ============================================================
# 尺寸令牌
# ============================================================

R_XS = 4
R_SM = 6
R_MD = 10
R_LG = 14
R_XL = 18

SP_1 = 4
SP_2 = 8
SP_3 = 12
SP_4 = 16
SP_5 = 20
SP_6 = 24

FONT_UI = 'Microsoft YaHei'
FONT_MONO = 'Consolas'

# ============================================================
# 字体
# ============================================================

def font(size=9, bold=False, mono=False, weight=None):
    f = QFont(FONT_MONO if mono else FONT_UI, size)
    if bold:
        f.setBold(True)
    if weight is not None:
        f.setWeight(weight)
    return f


# ============================================================
# 文本样式
# ============================================================

def text(color=INK, size=None, bold=False, mono=False, bg='transparent'):
    """通用文字样式。size/bold/mono 一般配合 font() 用，这里只管颜色。"""
    parts = [f'color: {color}', f'background: {bg}']
    if size is not None:
        parts.append(f'font-size: {size}px')
    if bold:
        parts.append('font-weight: bold')
    if mono:
        parts.append(f"font-family: '{FONT_MONO}'")
    return '; '.join(parts) + ';'


def title_style(size=11):
    return text(INK, size=size, bold=True)


def body_style(size=9):
    return text(INK_2, size=size)


def muted_style(size=8):
    return text(INK_3, size=size)


def faint_style(size=8):
    return text(INK_4, size=size)


# ============================================================
# 按钮
# ============================================================

def btn_primary(radius=R_MD, pad='0 24px', height=None):
    """主按钮：实心蓝 + 顶部高光线。"""
    h = f'min-height: {height}px;' if height else ''
    return f'''
        QPushButton {{
            color: #ffffff;
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {BLUE_700}, stop:1 {BLUE_500});
            border: 1px solid {BLUE_800};
            border-radius: {radius}px;
            padding: {pad};
            font-weight: bold;
            {h}
        }}
        QPushButton:hover {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {BLUE_600}, stop:1 {BLUE_400});
        }}
        QPushButton:pressed {{
            background: {BLUE_800};
            border-color: {BLUE_900};
        }}
        QPushButton:disabled {{
            background: {LINE_SOFT};
            border-color: {LINE};
            color: {INK_4};
        }}
    '''


def btn_secondary(radius=R_MD, pad='6px 18px'):
    """次按钮：白底蓝边。"""
    return f'''
        QPushButton {{
            color: {BLUE_700};
            background: {WHITE};
            border: 1px solid {BLUE_200};
            border-radius: {radius}px;
            padding: {pad};
        }}
        QPushButton:hover {{
            background: {BLUE_050};
            border-color: {BLUE_400};
        }}
        QPushButton:pressed {{
            background: {BLUE_100};
            border-color: {BLUE_500};
        }}
        QPushButton:disabled {{
            color: {INK_4};
            border-color: {LINE};
            background: {SURFACE};
        }}
    '''


def btn_hud(radius=R_MD, pad='6px 16px', accent=HUD_ACCENT):
    """深色 HUD 面板里的按钮：半透明青色底 + 青色描边 + 亮字。

    用于译文汇总这类深空蓝卡片内部，白底按钮放在上面会过于刺眼。
    """
    return f'''
        QPushButton {{
            color: {HUD_TEXT};
            background: rgba(56, 214, 255, 26);
            border: 1px solid {accent};
            border-radius: {radius}px;
            padding: {pad};
            font-weight: 600;
        }}
        QPushButton:hover {{
            background: rgba(56, 214, 255, 52);
            border-color: {HUD_TEXT};
        }}
        QPushButton:pressed {{ background: rgba(56, 214, 255, 78); }}
        QPushButton:disabled {{
            color: {HUD_DIM};
            border-color: rgba(90, 168, 255, 70);
            background: rgba(56, 214, 255, 10);
        }}
    '''


def btn_ghost(radius=R_MD, pad='4px 10px', color=BLUE_600):
    """文字按钮：无底无框，hover 才出底。"""
    return f'''
        QPushButton {{
            color: {color};
            background: transparent;
            border: 1px solid transparent;
            border-radius: {radius}px;
            padding: {pad};
            text-align: left;
        }}
        QPushButton:hover {{
            background: {BLUE_050};
            border-color: {BLUE_200};
        }}
        QPushButton:pressed {{ background: {BLUE_100}; }}
    '''


def btn_danger(radius=R_MD, pad='6px 18px', solid=False):
    """危险操作按钮。solid=True 为实心红。"""
    if solid:
        return f'''
            QPushButton {{
                color: #ffffff;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {DANGER}, stop:1 {DANGER_DEEP});
                border: 1px solid {DANGER_DEEP};
                border-radius: {radius}px;
                padding: {pad};
                font-weight: bold;
            }}
            QPushButton:hover {{ background: {DANGER_DEEP}; }}
            QPushButton:pressed {{ background: #B42318; }}
        '''
    return f'''
        QPushButton {{
            color: {DANGER_DEEP};
            background: #FFF4F2;
            border: 1px solid #FBD3CC;
            border-radius: {radius}px;
            padding: {pad};
        }}
        QPushButton:hover {{ background: #FFE7E3; border-color: #F5B5AA; }}
        QPushButton:pressed {{ background: #FFD6D0; }}
    '''


def btn_chip(color=BLUE_600, radius=R_SM, pad='3px 9px'):
    """小胶囊按钮（预设快捷项、标签筛选等）。"""
    return f'''
        QPushButton {{
            color: {color};
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {radius}px;
            padding: {pad};
        }}
        QPushButton:hover {{
            background: {BLUE_050};
            border-color: {BLUE_300};
        }}
        QPushButton:pressed {{ background: {BLUE_100}; }}
    '''


def btn_icon(radius=R_MD, size=34):
    """纯图标按钮（齿轮等）。"""
    return f'''
        QPushButton {{
            border: 1px solid {LINE};
            border-radius: {radius}px;
            background: {WHITE};
            padding: 0;
            min-width: {size}px; max-width: {size}px;
            min-height: {size}px; max-height: {size}px;
        }}
        QPushButton:hover {{
            background: {BLUE_050};
            border-color: {BLUE_300};
        }}
        QPushButton:pressed {{ background: {BLUE_100}; }}
    '''


# ============================================================
# 表单控件
# ============================================================

def input_qss(radius=R_MD, pad='7px 12px'):
    return f'''
        QLineEdit {{
            padding: {pad};
            border: 1px solid {LINE};
            border-radius: {radius}px;
            background: {WHITE};
            color: {INK};
            selection-background-color: {BLUE_200};
            selection-color: {INK};
        }}
        QLineEdit:hover {{ border-color: {BLUE_300}; }}
        QLineEdit:focus {{
            border-color: {BLUE_600};
            background: {BLUE_050};
        }}
        QLineEdit:disabled {{ background: {SURFACE}; color: {INK_4}; }}
    '''


def combo_qss(radius=R_MD, pad='7px 12px', font_size='9pt'):
    return f'''
        QComboBox {{
            padding: {pad};
            padding-right: 30px;
            border: 1px solid {LINE};
            border-radius: {radius}px;
            background: {WHITE};
            color: {INK};
            font-size: {font_size};
            min-height: 20px;
        }}
        QComboBox:hover {{ border-color: {BLUE_300}; background: {BLUE_050}; }}
        QComboBox:focus {{ border-color: {BLUE_600}; }}
        QComboBox::drop-down {{
            border: none;
            width: 26px;
            subcontrol-origin: padding;
            subcontrol-position: center right;
        }}
        QComboBox::down-arrow {{
            image: none;
            border-left: 4px solid transparent;
            border-right: 4px solid transparent;
            border-top: 5px solid {INK_3};
            width: 0; height: 0;
        }}
        QComboBox QAbstractItemView {{
            border: 1px solid {LINE};
            border-radius: {radius}px;
            background: {WHITE};
            padding: 4px;
            outline: 0;
            selection-background-color: {BLUE_100};
            selection-color: {BLUE_800};
        }}
    '''


def checkbox_qss(accent=BLUE_600, box=18, radius=5):
    return f'''
        QCheckBox {{ color: {INK_2}; spacing: 8px; }}
        QCheckBox::indicator {{
            width: {box}px; height: {box}px;
            border-radius: {radius}px;
            border: 1.5px solid {INK_4};
            background: {WHITE};
        }}
        QCheckBox::indicator:hover {{ border-color: {accent}; }}
        QCheckBox::indicator:checked {{
            border-color: {accent};
            background: {accent};
            image: url("{_CHECK_SVG}");
        }}
        QCheckBox::indicator:disabled {{
            border-color: {LINE};
            background: {SURFACE};
        }}
        QCheckBox::indicator:checked:disabled {{
            border-color: {INK_4};
            background: {INK_4};
            image: url("{_CHECK_SVG}");
        }}
    '''


def radio_qss(accent=BLUE_600):
    return f'''
        QRadioButton {{ color: {INK_2}; spacing: 8px; }}
        QRadioButton::indicator {{
            width: 16px; height: 16px;
            border-radius: 9px;
            border: 1.5px solid {INK_4};
            background: {WHITE};
        }}
        QRadioButton::indicator:hover {{ border-color: {accent}; }}
        QRadioButton::indicator:checked {{
            border: 5px solid {accent};
            background: {WHITE};
        }}
    '''


def slider_qss(accent=BLUE_600):
    return f'''
        QSlider::groove:horizontal {{
            border: none; height: 4px;
            background: {LINE}; border-radius: 2px;
        }}
        QSlider::sub-page:horizontal {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {BLUE_700}, stop:1 {BLUE_400});
            border-radius: 2px;
        }}
        QSlider::handle:horizontal {{
            background: {WHITE};
            width: 16px; height: 16px;
            margin: -6px 0;
            border-radius: 8px;
            border: 2px solid {accent};
        }}
        QSlider::handle:horizontal:hover {{ border-color: {BLUE_800}; }}
        QSlider::handle:horizontal:pressed {{ background: {BLUE_050}; }}
    '''


def scrollbar_qss(width=6):
    return f'''
        QScrollArea {{ background: transparent; border: none; }}
        QScrollBar:vertical {{
            background: transparent; width: {width}px; margin: 2px;
        }}
        QScrollBar::handle:vertical {{
            background: {BLUE_200};
            border-radius: {width // 2}px;
            min-height: 30px;
        }}
        QScrollBar::handle:vertical:hover {{ background: {BLUE_400}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
    '''


def hud_scrollbar_qss(width=6):
    return f'''
        QScrollArea {{ background: transparent; border: none; }}
        QScrollBar:vertical {{
            background: rgba(255,255,255,18);
            width: {width}px; margin: 0; border-radius: {width // 2}px;
        }}
        QScrollBar::handle:vertical {{
            background: rgba(120,190,255,140);
            border-radius: {width // 2}px; min-height: 30px;
        }}
        QScrollBar::handle:vertical:hover {{ background: rgba(120,190,255,220); }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
    '''


# ============================================================
# 容器
# ============================================================

def card_qss(name='settingCard', radius=R_LG, selected=False):
    """亮色卡片：白底 + 发丝线，hover 提亮边框。"""
    if selected:
        return f'''
            QFrame#{name} {{
                background: {BLUE_050};
                border: 1.5px solid {BLUE_600};
                border-radius: {radius}px;
            }}
        '''
    return f'''
        QFrame#{name} {{
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {radius}px;
        }}
        QFrame#{name}:hover {{ border-color: {BLUE_300}; }}
    '''


def hud_panel_qss(name, radius=R_LG, soft=False, strong=False):
    """深空蓝 HUD 面板（叠在游戏画面上）。"""
    bg = HUD_BG_SOFT if soft else HUD_BG
    line = HUD_LINE_STRONG if strong else HUD_LINE
    return f'''
        QFrame#{name} {{
            background: {bg};
            border: 1px solid {line};
            border-radius: {radius}px;
        }}
    '''


def hairline_qss(color=LINE):
    return (
        'background: qlineargradient(x1:0, y1:0, x2:1, y2:0, '
        f'stop:0 transparent, stop:0.12 {color}, stop:0.88 {color}, stop:1 transparent);'
    )


def badge_qss(color=BLUE_600):
    """小徽标：同色系半透明底 + 细边。"""
    return (
        f'color: {color}; background: {color}14; border: 1px solid {color}40; '
        f'border-radius: 8px; padding: 2px 8px;'
    )


def keycap_qss():
    return (
        f'color: {BLUE_700}; background: {BLUE_050}; '
        f'border: 1px solid {BLUE_200}; border-radius: {R_XS}px; padding: 3px 8px;'
    )


def value_pill_qss():
    return (
        f'color: {BLUE_700}; background: {BLUE_050}; border: 1px solid {BLUE_200}; '
        f'border-radius: {R_SM}px; padding: 3px 8px; font-weight: bold;'
    )


# ============================================================
# 菜单 / 提示 / 对话框
# ============================================================

def menu_qss():
    return f'''
        QMenu {{
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_MD}px;
            padding: 6px;
        }}
        QMenu::item {{
            padding: 7px 22px;
            color: {INK_2};
            border-radius: {R_SM}px;
        }}
        QMenu::item:selected {{
            background: {BLUE_050};
            color: {BLUE_700};
        }}
        QMenu::separator {{
            height: 1px;
            background: {LINE_SOFT};
            margin: 4px 8px;
        }}
    '''


def dialog_qss():
    """模态对话框：主窗口是透明无边框窗口，子对话框必须自备不透明底。"""
    return f'''
        QMessageBox, QInputDialog, QDialog {{
            background-color: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_MD}px;
        }}
        QLabel {{ color: {INK}; }}
        QPushButton {{
            background-color: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_SM}px;
            padding: 6px 20px;
            color: {INK_2};
            min-width: 70px;
        }}
        QPushButton:hover {{ background-color: {BLUE_050}; border-color: {BLUE_300}; color: {BLUE_700}; }}
        QPushButton:pressed {{ background-color: {BLUE_100}; }}
        QPushButton:default {{
            background-color: {BLUE_600};
            border-color: {BLUE_700};
            color: #ffffff;
        }}
        QPushButton:default:hover {{ background-color: {BLUE_500}; }}
        QComboBox {{
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_SM}px;
            padding: 4px 8px;
            color: {INK};
        }}
        QComboBox::drop-down {{ border: none; }}
        QListWidget {{
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_SM}px;
            color: {INK};
            padding: 4px;
        }}
        QListWidget::item {{ padding: 6px 8px; border-radius: {R_SM}px; }}
        QListWidget::item:selected {{ background: {BLUE_100}; color: {BLUE_800}; }}
        QLineEdit {{
            background: {WHITE};
            border: 1px solid {LINE};
            border-radius: {R_SM}px;
            padding: 4px 8px;
            color: {INK};
        }}
        QLineEdit:focus {{ border-color: {BLUE_600}; }}
    '''


# ============================================================
# 全局样式
# ============================================================

def app_stylesheet():
    """应用级样式：只管与具体窗口无关的公共件（提示框等）。"""
    return f'''
        QToolTip {{
            background-color: {BLUE_900};
            color: {WHITE};
            border: 1px solid {BLUE_700};
            border-radius: {R_SM}px;
            padding: 5px 9px;
        }}
        QToolTip::label {{ color: {WHITE}; }}
    '''


def apply_theme(app):
    """入口处调用一次。"""
    app.setStyleSheet(app_stylesheet())


# ============================================================
# 科幻角标（HUD corner ticks）
# ============================================================

def draw_corner_ticks(painter, rect, color, length=14, inset=0, width=1.5):
    """在矩形四角画 L 形角标，简洁的科幻感来源。"""
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.FlatCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    x0, y0 = rect.x() + inset, rect.y() + inset
    x1, y1 = rect.x() + rect.width() - 1 - inset, rect.y() + rect.height() - 1 - inset
    for (cx, cy, dx, dy) in (
        (x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1),
    ):
        painter.drawLine(cx, cy, cx + dx * length, cy)
        painter.drawLine(cx, cy, cx, cy + dy * length)
