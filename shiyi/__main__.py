"""译界 TransLens 入口：python -m shiyi

支持自动重启：当引导对话框完成后，会通过 QApplication.exit(RESTART_EXIT_CODE)
触发重启，主程序检测退出码后用子进程重新启动自身。
"""

import os
import sys
import subprocess


# 引导对话框完成后的重启退出码（需与 welcome_wizard.RESTART_EXIT_CODE 一致）
RESTART_EXIT_CODE = 1001

# 随包使用说明的文件名（放在 exe / 项目根旁边）
MANUAL_NAMES = ('使用说明.html', 'manual.html')


def find_manual():
    """在可写根（exe 所在目录 / 项目根）找使用说明，返回绝对路径或 None。"""
    from shiyi.config import PROJECT_ROOT
    for name in MANUAL_NAMES:
        path = os.path.join(PROJECT_ROOT, name)
        if os.path.exists(path):
            return path
    return None


def open_manual(silent=False):
    """用系统默认浏览器打开使用说明。找不到时静默返回 False。"""
    import pathlib
    import webbrowser
    path = find_manual()
    if not path:
        if not silent:
            print('未找到使用说明文件：%s' % ' / '.join(MANUAL_NAMES))
        return False
    try:
        webbrowser.open(pathlib.Path(path).as_uri())
    except Exception:
        return False
    return True


def open_manual_once():
    """首次运行自动弹出使用说明，之后不再打扰（可用托盘菜单随时打开）。"""
    from shiyi.config import config, save_config
    if config.get('manual_opened', False):
        return
    if open_manual(silent=True):
        config['manual_opened'] = True
        save_config(config)


def main():
    from shiyi.win_desktop import (acquire_single_instance, ensure_start_menu_shortcut,
                                   install_activate_handler, notify_existing_instance,
                                   release_single_instance, set_app_user_model_id)

    # 连点两次快捷方式：已有主实例就把它唤回前台并立刻退出，不再叠一扇窗口。
    if not acquire_single_instance():
        notify_existing_instance()
        return 0
    # 必须在 QApplication / 窗口创建前设置：任务栏才把本程序当成独立应用，
    # 而不是并入「Python / IDLE」的按钮里。
    set_app_user_model_id()
    # 开始菜单快捷方式决定任务栏按钮的显示名（译界）与图标；首次运行创建。
    ensure_start_menu_shortcut()

    from PySide6.QtWidgets import QApplication
    from shiyi.config import config
    from shiyi.logo import load_logo_icon
    from shiyi.ui import theme
    from shiyi.ui.settings_window import SettingsWindow

    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setWindowIcon(load_logo_icon(256))
    # 统一视觉系统（蓝白 + 简洁科幻），所有界面只从 theme 取色
    theme.apply_theme(app)

    # 启动即进入主界面（选择翻译用途），不再自动弹配置向导。
    # 首次翻译时由 SettingsWindow._ensure_api_key_ready() 推荐配置 API Key；
    # 想重走语言 / 引擎 / 预设引导，用「设置 → 初始化」手动打开向导。

    window = SettingsWindow()
    install_activate_handler(window.restore_from_tray)
    window._center_on_screen()
    window.show()

    from PySide6.QtCore import QTimer
    # 首次运行弹一次说明书；延后一点，别和主窗口抢焦点
    QTimer.singleShot(1200, open_manual_once)
    # 已配置 AI Key 时不再每次启动都强制打开配置页；未配置时才走快速设置。
    ai_key_ready = bool(str((config.get('ai') or {}).get('api_key') or '').strip())
    if '--setup-ai' in sys.argv[1:] and not ai_key_ready:
        QTimer.singleShot(400, window.open_ai_setup)
    exit_code = app.exec()
    # 保存窗口状态（如有需要）
    if exit_code == RESTART_EXIT_CODE:
        # 先释放单实例互斥量，否则拉起的“新实例”会误判已有实例在运行而直接退出
        release_single_instance()
        # 用子进程重启，传递相同参数
        # 打包成 exe 后不能再用 `-m shiyi`，直接重跑自身即可
        if getattr(sys, 'frozen', False):
            subprocess.Popen([sys.executable] + sys.argv[1:])
        else:
            subprocess.Popen([sys.executable, '-m', 'shiyi'] + sys.argv[1:])
        sys.exit(0)
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
