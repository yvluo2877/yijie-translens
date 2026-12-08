"""离线回归检查：不需要 Steam 窗口、不发起真实 API 请求。

运行：
    QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe tools/offline_checks.py
"""

import os
import sys
import tempfile

sys.path.insert(0, os.getcwd())
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint

app = QApplication([])

import numpy as np

import shiyi.worker as w
from shiyi.worker import TranslationWorker
from shiyi.config import config, DEFAULT_CONFIG
from shiyi.ui.floating_ball import FloatingBall
from shiyi.ui.reading_page import TranslationPage
from shiyi import api_stats
from shiyi import translate_cache as _translate_cache

# 整轮自检不许碰真实缓存库（data/translate_cache.db）：切到临时库，
# 否则 check_clear_chip 点「清空」会真的清掉用户缓存。
_CACHE_DB_KEEP = _translate_cache._CACHE_DB
_translate_cache.set_db_path(
    os.path.join(tempfile.mkdtemp(prefix='shiyi_offline_'), 'cache.db'))


def check_worker_early_return_emits_batch_done():
    """OCR 无结果时也必须发出 batch_done，否则悬浮球会一直 busy。"""
    w._HAS_DXGI = False
    w._HAS_ADV_OCR = False
    w.is_window_minimized = lambda h: False
    w.get_window_rect = lambda h: (0, 0, 100, 100)
    w.capture_window = lambda h: np.zeros((100, 100, 3), dtype=np.uint8)
    w._get_ocr = lambda: (lambda img, **kw: ([], []))
    config['enable_multi_scale'] = False
    config['enable_temporal_filter'] = False

    worker = TranslationWorker('en', 'zh-CN', mode='window',
                               target_hwnd=1, provider='mymemory')
    events = []
    worker.batch_done.connect(lambda: events.append('batch_done'))
    worker.finished_status.connect(lambda s: events.append('status:' + s))
    worker.finished_error.connect(lambda s: events.append('error:' + s))
    worker.run()
    assert 'batch_done' in events, '提前返回路径未发出 batch_done: %r' % events
    print('[ok] worker 提前返回仍会收尾:', events)


def check_single_shot_keeps_translation():
    """点按模式只有一帧：不能因时空滤波把全部译文丢掉。"""
    box = [[0, 0], [140, 0], [140, 18], [0, 18]]
    w._get_ocr = lambda: (lambda img, **kw: (
        [(box, 'Subscribe to Workshop item', 0.95)], []))
    w.translate_one = lambda t, s, d, p: '订阅创意工坊物品'
    temporal_calls = []
    w.temporal_filter = lambda texts, n: (temporal_calls.append(n) or set())
    config['enable_cache'] = False
    config['enable_multi_scale'] = False
    config['enable_temporal_filter'] = True
    config['temporal_confirm_frames'] = 2

    worker = TranslationWorker('auto', 'zh-CN', mode='window',
                               target_hwnd=1, provider='mymemory',
                               single_shot=True)
    results = []
    events = []
    worker.result_ready.connect(lambda b, text: results.append(text))
    worker.batch_done.connect(lambda: events.append('batch_done'))
    worker.run()
    print('[ok] 点按模式译文:', results, '事件:', events)
    assert results, '点按模式译文被时空滤波丢掉了'
    assert not temporal_calls, '点按模式不应跑时空滤波: %r' % temporal_calls
    assert 'batch_done' in events


def check_ball_signals_and_reading_page():
    ball = FloatingBall()
    for name in ('clicked', 'restore_requested', 'stop_requested', 'quit_requested'):
        assert hasattr(ball, name), '悬浮球缺少信号: ' + name

    page = TranslationPage()
    page.add('测试译文')
    page.set_api_calls(3)
    print('[ok] 汇总页标签:', page.count_lbl.text())
    assert 'API 3 次' in page.count_lbl.text()
    page.close()


def check_glossary_word_boundary():
    """术语只匹配完整单词：BETA 里的 T、BlueStacks 里的 Stack 不能被误替换。"""
    from shiyi.translation import _glossary_pre, _glossary_post

    g = {'T': '恐怖方', 'CT': '反恐方', 'CT Side': '反恐边',
         'Stack': '叠人', 'GG': '好局', 'Pre-aim': '预瞄'}

    # 子串误伤：不应产生任何占位符，还原后原样
    out, m = _glossary_pre('BETA Totally BlueStacks', g)
    assert '[[G' not in out, ('子串被误替换', out)
    assert _glossary_post(out, m) == 'BETA Totally BlueStacks'

    # 完整单词命中，且长词优先（CT Side 不能被拆成 CT + Side）
    out, m = _glossary_pre('T CT CT Side Stack GG Pre-aim', g)
    restored = _glossary_post(out, m)
    assert restored == '恐怖方 反恐方 反恐边 叠人 好局 预瞄', restored

    # 占位符不能被后续短术语二次命中（旧版逐个 replace 会踩这个坑）
    g2 = {'G0': '零号', 'T': '恐怖方'}
    out2, m2 = _glossary_pre('T', g2)
    assert _glossary_post(out2, m2) == '恐怖方', (out2, m2)

    # 真实术语表：之前出问题的那句话不再产生「恐怖方 / 叠人」污染
    from shiyi.config import game_dict
    out3, m3 = _glossary_pre('BETA Totally BlueStacks SakuraFrp', game_dict)
    assert out3 == 'BETA Totally BlueStacks SakuraFrp', out3
    print('[ok] 术语边界:', out, '=>', restored)


def check_reading_passthrough():
    """译文页默认鼠标穿透，且可切换到可交互模式。"""
    from PySide6.QtCore import Qt
    from shiyi.ui.reading_page import TranslationPage

    page = TranslationPage()
    # 置顶标志必须保留，否则译文页会被普通窗口盖住看不见（穿透改动曾误删此项）。
    assert page.windowFlags() & Qt.WindowStaysOnTopHint, '译文页必须置顶'
    assert page.is_passthrough(), '译文页默认应开启鼠标穿透'
    assert not page.is_opaque(), '译文页默认应为深蓝半透明背景'
    assert page.windowFlags() & Qt.WindowTransparentForInput, \
        '穿透模式应带 WindowTransparentForInput（Qt 原生，能正确管理分层合成）'

    page.set_passthrough(False, save=False)
    assert not page.is_passthrough()
    assert not (page.windowFlags() & Qt.WindowTransparentForInput)
    assert '可交互' in page.hint_lbl.text()

    page.set_passthrough(True, save=False)
    assert page.windowFlags() & Qt.WindowTransparentForInput
    assert '穿透' in page.hint_lbl.text()

    # 背景开关：深蓝实底 <-> 深蓝半透明，提示文字同步。
    # 两种模式都必须保留 WA_TranslucentBackground：穿透用的 layered 窗口
    # 只有走 per-pixel alpha 才上屏，不透明窗口被 layered 会整块不可见。
    assert page.testAttribute(Qt.WA_TranslucentBackground), '必须走透明渲染路径'
    assert '深蓝半透明' in page.hint_lbl.text()
    page.set_opaque(True, save=False)
    assert page.is_opaque()
    assert page.testAttribute(Qt.WA_TranslucentBackground)
    assert '深蓝实底' in page.hint_lbl.text()
    page.set_opaque(False, save=False)
    assert not page.is_opaque()
    assert '深蓝半透明' in page.hint_lbl.text()
    # 切背景不应丢掉置顶与穿透
    assert page.windowFlags() & Qt.WindowStaysOnTopHint, '切背景后置顶丢失'
    assert page.windowFlags() & Qt.WindowTransparentForInput, '切背景后穿透丢失'

    # Windows 上验证 WS_EX_TRANSPARENT 真的让鼠标命中下层窗口。
    # offscreen 平台 winId() 是伪句柄，无法做 Win32 命中测试。
    if os.name == 'nt' and os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        page.place()
        page.show()
        page.raise_()
        page.activateWindow()
        app.processEvents()
        r = wintypes.RECT()
        u.GetWindowRect(int(page.winId()), ctypes.byref(r))
        pt = wintypes.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        own = int(page.winId())
        assert u.WindowFromPoint(pt) != own, '穿透开启时鼠标仍命中译文页'
        page.set_passthrough(False, save=False)
        app.processEvents()
        assert u.WindowFromPoint(pt) == own, '关闭穿透后鼠标未命中译文页'
        page.set_passthrough(True, save=False)
        page.close()
    print('[ok] 译文页鼠标穿透切换正常（含 Win32 命中验证）')


def check_loading_spinner():
    """点击悬浮球后，悬浮球与译文页都应显示转圈加载，完成后清除。"""
    from shiyi.ui.floating_ball import FloatingBall
    from shiyi.ui.reading_page import TranslationPage

    ball = FloatingBall()
    page = TranslationPage()
    assert ball.label.text() == '译'
    assert page.loading_lbl.text() == ''

    ball.set_busy(True)
    page.set_loading(True)
    assert ball._spin_timer.isActive(), '悬浮球转圈定时器应启动'
    assert page._spin_timer.isActive(), '译文页转圈定时器应启动'
    assert ball.label.text() in ball._spin_frames, '悬浮球应显示转圈字符'
    assert '翻译中' in page.loading_lbl.text(), '译文页应显示翻译中'
    # 加载遮罩必须浮出来，否则转圈混在游戏画面里看不清
    # （父窗口未显示时 isVisible() 恒为 False，这里用 isHidden 判断显隐意图）
    assert not page.overlay.isHidden(), '加载遮罩应显示'
    assert page.overlay_spin.text() in page._spin_frames, '遮罩应显示转圈字符'
    assert '翻译' in page.overlay_text.text()

    ball.set_busy(False)
    page.set_loading(False)
    assert not ball._spin_timer.isActive(), '完成后悬浮球转圈应停止'
    assert not page._spin_timer.isActive(), '完成后译文页转圈应停止'
    assert ball.label.text() == '译'
    assert page.loading_lbl.text() == ''
    assert page.overlay.isHidden(), '完成后遮罩应隐藏'
    ball.close()
    page.close()
    print('[ok] 加载转圈动画启停正常')


def check_api_stats():
    api_stats.reset()
    api_stats.record()
    api_stats.record_tokens(42)
    snap = api_stats.snapshot()
    assert snap == {'requests': 1, 'tokens': 42}, snap
    print('[ok] API 计数:', snap)


def check_collapse_toggle():
    """译文汇总 / 病毒风险：默认收起成左侧细长条，点箭头展开，再点收起。"""
    import types

    import shiyi.ui.collapse as collapse_mod
    import shiyi.ui.risk_panel as risk_mod
    from shiyi.risk import LEVEL_SAFE
    from shiyi.ui.reading_page import TranslationPage
    from shiyi.ui.risk_panel import RiskPanel

    # 回归用例不落盘，避免把测试态写进 config.json
    collapse_mod.save_config = lambda cfg: None
    risk_mod.make_click_through = lambda w: None

    # 默认值看 DEFAULT_CONFIG；本机 config.json 里是用户自己的开关状态，不能拿来断言
    assert DEFAULT_CONFIG.get('reading_collapsed') is True, '译文汇总默认应收起'
    assert DEFAULT_CONFIG.get('risk_collapsed') is False, '病毒风险默认应展开'

    # 面板构造时读的是运行时 config，先把两个折叠开关拨回默认值再测
    _saved = {k: config.get(k) for k in ('reading_collapsed', 'risk_collapsed')}
    config['reading_collapsed'] = DEFAULT_CONFIG['reading_collapsed']
    config['risk_collapsed'] = DEFAULT_CONFIG['risk_collapsed']

    page = TranslationPage()
    page.show_page()
    tab = page._collapse.tab
    assert page.is_collapsed(), '译文汇总初始应收起'
    assert page.isHidden(), '收起时正文窗口应隐藏'
    assert not tab.isHidden(), '收起时应显示左侧细长条'
    assert (tab.width(), tab.height()) == (52, 96), '细长条尺寸不对'
    assert tab._label == '译文', '译文箭头应带「译文」小字标签'
    assert tab._expanded is False, '收起时箭头应指向右（▶）'

    tab.clicked.emit()
    assert not page.is_collapsed(), '点箭头后应展开'
    assert not page.isHidden(), '展开后正文应显示'
    assert tab._expanded is True, '展开后箭头应指向左（◀）'

    tab.clicked.emit()
    assert page.is_collapsed() and page.isHidden(), '再点应收回细长条'
    assert tab._expanded is False
    page.close()

    panel = RiskPanel()
    assert not panel.is_collapsed(), '病毒风险默认应展开（一有结果就显示）'
    assert panel._collapse.tab.isHidden(), '没有报告时不该出现箭头'
    assert panel._collapse.tab._label == '风险', '风险箭头应带「风险」小字标签'
    report = types.SimpleNamespace(
        level=LEVEL_SAFE, level_name='安全', score=92, comments=12,
        subs=None, favorites=8, ratio=0.5, comments_closed=False,
        reasons=['评论/订阅比值正常'], source='rule')
    panel.set_report(report)
    rtab = panel._collapse.tab
    assert not panel.isHidden(), '默认展开时风险卡片应直接显示，无需再点箭头'
    assert not rtab.isHidden(), '有报告后应显示箭头'
    rtab.clicked.emit()
    assert panel.is_collapsed() and panel.isHidden(), '点箭头应收起'
    rtab.clicked.emit()
    assert not panel.is_collapsed() and not panel.isHidden(), '再点应展开'
    assert rtab._expanded is True

    # 两条箭头都贴屏幕左边缘，纵向错开不重叠（先都收回到贴边状态）
    if not panel.is_collapsed():
        panel.set_collapsed(True, save=False)
    assert tab.x() <= 4 and rtab.x() <= 4, '箭头应贴屏幕最左侧'
    assert rtab.y() - tab.y() >= 100, '两条箭头不应重叠'
    panel.close()
    for k, v in _saved.items():
        if v is not None:
            config[k] = v
    print('[ok] 折叠箭头：默认收起 / 展开收起 / 箭头翻转 / 左边缘贴边')


def check_purpose_and_workshop():
    """翻译用途（视觉小说实时 / 页面翻译点按）/ 创意工坊开关 / 深度分析入口。"""
    import shiyi.ui.settings_window as sw_mod
    from shiyi.ui.settings_window import SettingsWindow

    # 回归用例不落盘，也不预热 OCR
    sw_mod.save_config = lambda cfg: None
    SettingsWindow._preload_ocr = lambda self: None

    saved = {k: config.get(k) for k in ('translation_purpose', 'workshop_mode')}
    win = None
    try:
        win = SettingsWindow()

        # 1) 页面翻译：按钮选中，不走实时轮询
        config['translation_purpose'] = 'page'
        config['workshop_mode'] = False
        win._refresh_purpose_ui()
        assert win.btn_purpose_page.isChecked(), '页面翻译按钮应选中'
        assert not win.btn_purpose_vn.isChecked()
        assert win._current_purpose() == 'page'
        assert win._is_realtime() is False, '页面翻译不应走实时轮询'

        # 2) 切到视觉小说：走实时轮询
        win._on_purpose_selected('vn')
        assert config['translation_purpose'] == 'vn'
        assert win.btn_purpose_vn.isChecked(), '视觉小说按钮应选中'
        assert win._is_realtime() is True, '视觉小说应走实时轮询'

        # 2.1) 实时轮询定时器能起能停
        win._start_realtime()
        assert win.timer is not None and win.timer.isActive(), '视觉小说应启动实时轮询'
        win._stop_realtime()
        assert not win.timer.isActive(), '停止后实时轮询应关闭'

        # 3) 打开创意工坊开关：用途=创意工坊，用途按钮置灰、停在点按流程
        win._on_workshop_toggled(True)
        assert config['workshop_mode'] is True
        assert win._current_purpose() == 'workshop'
        assert win._is_realtime() is False, '创意工坊是点按流程'
        assert not win.btn_purpose_vn.isEnabled(), '创意工坊时用途按钮应置灰'
        assert win.btn_purpose_page.isChecked(), '创意工坊应停在页面翻译（点按）'

        # 4) 翻译结束后才出现「AI 深度分析」入口，且入口在译文汇总页内
        win.running = True
        win.stop_translation()
        assert not win.btn_workshop_analyze.isHidden(), '创意工坊翻译结束后应出现深度分析入口'
        assert win.reading_page.isAncestorOf(win.btn_workshop_analyze), '入口应位于译文汇总页内'

        # 5) 换回页面翻译：入口收起
        win._on_purpose_selected('page')
        assert win.btn_workshop_analyze.isHidden(), '非创意工坊不应出现分析入口'
    finally:
        if win is not None:
            try:
                win.close()
            except Exception:
                pass
        for k, v in saved.items():
            config[k] = v

    # 6) 没配 AI / 没识别到文字时，analyze() 必须返回中文错误而不是抛异常
    from shiyi.workshop import analyze

    r = analyze(['测试文本'])
    assert r['ok'] is False and 'AI' in r['error'], f'缺模型时应给出提示: {r}'
    r2 = analyze([])
    assert r2['ok'] is False and '没有拿到' in r2['error'], f'空文本应给出提示: {r2}'

    # 7) 结果窗口能组装并复制全文
    from PySide6.QtWidgets import QApplication as _QApp

    from shiyi.ui.workshop_dialog import WorkshopResultDialog
    dlg = WorkshopResultDialog({
        'ok': True, 'title': 'Test Mod', 'summary': '摘要', 'type': '类型',
        'safety': '安全', 'popularity': '热度', 'tips': ['建议一', '建议二'],
        'verdict': '值得装', 'subscriptions': 1234, 'file_id': '3760000001'})
    dlg._copy_all()
    copied = _QApp.clipboard().text()
    assert 'Test Mod' in copied and '建议一' in copied, f'复制全文不完整: {copied[:80]}'
    dlg.close()
    print('[ok] 翻译用途切换 / 创意工坊开关 / 分析入口显隐')


def check_api_key_prompt():
    """首次翻译推荐配置 API Key：配置 / 免费两条路径，只弹一次；启动落在主界面"""
    import os as _os

    import shiyi.ui.api_prompt as ap_mod
    import shiyi.ui.settings_window as sw_mod
    from shiyi.ui.settings_window import SettingsWindow

    sw_mod.save_config = lambda cfg: None
    SettingsWindow._preload_ocr = lambda self: None

    keys = ('api_prompt_done', 'translation_source')
    saved = {k: config.get(k) for k in keys}
    saved_prov = {k: dict(config.get(k) or {})
                  for k in ('ai', 'deepl', 'baidu', 'youdao')}

    calls = []
    real_ask = ap_mod.ask_api_key
    win = None
    try:
        win = SettingsWindow()

        # 0) 启动就应该是主界面（用途选择），不是配置面板
        assert win.settings_panel.isHidden(), '启动时不应打开设置面板'
        main_src = open(_os.path.join(_os.path.dirname(__file__), '..',
                                      'shiyi', '__main__.py'),
                        encoding='utf-8').read()
        assert 'WelcomeWizard' not in main_src, '启动不应自动弹配置向导'

        # 模拟新用户：一个 Key 都没有
        config['ai'] = {'base_url': '', 'api_key': '', 'model': ''}
        config['deepl'] = {'api_key': ''}
        config['baidu'] = {'appid': '', 'secret': ''}
        config['youdao'] = {'appid': '', 'secret': ''}
        win.settings_panel.current_provider = 'baidu'
        config['translation_source'] = 'baidu'
        config['api_prompt_done'] = False

        # 1) 选「免费」：切到 MyMemory，标记已提示，允许继续
        ap_mod.ask_api_key = lambda parent=None: (calls.append(1), 'free')[1]
        assert win._ensure_api_key_ready() is True, '选免费后应允许开始翻译'
        assert len(calls) == 1, '首次翻译应弹一次提示'
        assert config['api_prompt_done'] is True
        assert win.settings_panel.current_provider == 'mymemory', '选免费应切到 MyMemory'
        assert config['translation_source'] == 'mymemory'

        # 2) 再次开始：不再弹
        assert win._ensure_api_key_ready() is True
        assert len(calls) == 1, '提示只应弹一次'

        # 3) 选「去配置」：跳到 API Key 界面，且本次不开始翻译
        config['api_prompt_done'] = False
        opened = []
        win.open_ai_setup = lambda: opened.append(1)
        ap_mod.ask_api_key = lambda parent=None: (calls.append(2), 'configure')[1]
        assert win._ensure_api_key_ready() is False, '选配置后本次不应开始翻译'
        assert opened, '应跳转到 API Key 配置界面'
        assert config['api_prompt_done'] is True

        # 4) start_translation 在选「配置」时必须原地返回（不进入运行态）
        config['api_prompt_done'] = False
        win.running = False
        win.start_translation()
        assert win.running is False, '未配置 Key 时不应进入运行态'

        # 5) 已填过 Key 的老用户：静默放行，不弹
        before = len(calls)
        config['api_prompt_done'] = False
        config['ai'] = {'base_url': 'https://api.deepseek.com/v1',
                        'api_key': 'sk-test', 'model': 'deepseek-chat'}
        ap_mod.ask_api_key = lambda parent=None: (calls.append(3), 'free')[1]
        assert win._ensure_api_key_ready() is True
        assert len(calls) == before, '已有 Key 时不应再弹提示'
        assert config['api_prompt_done'] is True
        print('[ok] 首次翻译推荐 API Key / 只弹一次 / 启动落在主界面')
    finally:
        ap_mod.ask_api_key = real_ask
        for k, v in saved_prov.items():
            config[k] = v
        for k, v in saved.items():
            config[k] = v
        if win is not None:
            try:
                win.close()
            except Exception:
                pass


def check_quit_button():
    """一键退出：按钮在主界面、与开始翻译同一行，点击后移除托盘并结束进程。"""
    from shiyi.ui import settings_window as sw

    win = sw.SettingsWindow()
    # 关掉 os._exit 兜底，否则定时器会把测试进程直接干掉
    win._hard_quit_fallback = False
    win.show()
    app.processEvents()
    try:
        assert not win.btn_quit.isHidden(), '退出按钮应默认可见'
        assert win.btn_quit.text() == '退出', '按钮文案应为「退出」'
        assert (win.btn_quit.width(), win.btn_quit.height()) == (92, 50)
        assert win.btn_quit.toolTip(), '退出按钮应有提示文案'

        # 与「开始翻译」并排：同一行、位于其右侧
        assert win.btn_quit.y() == win.btn_toggle.y(), '应与开始翻译同一行'
        assert win.btn_quit.x() > win.btn_toggle.x(), '应位于开始翻译右侧'
        assert win.btn_quit.x() + win.btn_quit.width() <= win.width(), '不应超出窗口右边界'

        called = []
        real_quit, real_exit = QApplication.quit, os._exit
        QApplication.quit = lambda *a, **k: called.append('quit')
        os._exit = lambda *a, **k: called.append('exit')
        try:
            win.tray.show()
            win.btn_quit.click()
        finally:
            QApplication.quit, os._exit = real_quit, real_exit

        assert called == ['quit'], f'应调用 QApplication.quit，实际 {called}'
        assert not win.tray.isVisible(), '退出后托盘图标必须移除'
        assert win.isHidden(), '退出后主窗口应隐藏'
        print('[ok] 一键退出：停止翻译 / 移除托盘 / 结束进程')
    finally:
        try:
            win.tray.hide()
            win.close()
        except Exception:
            pass


def check_clear_chip():
    """译文页清空按钮：有内容才出现，点一下清空全部译文并重置去重。"""
    import shiyi.ui.collapse as collapse_mod
    collapse_mod.save_config = lambda cfg: None
    from shiyi.ui.reading_page import TranslationPage

    page = TranslationPage()
    page._collapse.set_expanded(True, save=False)
    page.show_page()
    app.processEvents()
    chip = page._clear_chip
    assert chip.isHidden(), '没有译文时不该出现清空按钮'

    for t in ('第一段译文', '第二段译文', '第三段译文'):
        page.add(t)
    app.processEvents()
    assert not chip.isHidden(), '有译文后应出现清空按钮'
    assert len(page._items) == 3, '三段译文都应入页'

    # 贴在「共 N 段」左侧，且不越出面板左边界
    cnt = page.count_lbl.mapToGlobal(QPoint(0, 0))
    assert chip.x() + chip.width() <= cnt.x(), '清空按钮应在计数标签左侧'
    assert chip.x() >= page.x(), '清空按钮不应越出面板左边界'
    assert chip.isVisible() and chip.btn.isVisible(), '按钮本身应可见'
    # 译文页本身可能开着穿透，但按钮窗口自己不能带穿透标志，否则点不到
    from PySide6.QtCore import Qt as _Qt
    assert not (chip.windowFlags() & _Qt.WindowTransparentForInput), \
        '清空按钮窗口不应带穿透标志'

    chip.btn.click()
    app.processEvents()
    assert page._items == [], '点清空后译文应全部移除'
    assert page.count_lbl.text().startswith('共 0 段'), '计数应归零'
    assert chip.isHidden(), '清空后按钮应隐藏'

    # 去重集合已重置：同一句还能再次显示
    page.add('第一段译文')
    assert len(page._items) == 1, '清空后去重集合应重置'
    page.close()
    print('[ok] 译文页清空按钮：有内容才显示 / 一键清空 / 去重重置')


def check_workshop_api():
    """创意工坊深度分析：走 Steam 接口，不抓评论，不做截图 OCR"""
    import json as _json

    import shiyi.workshop as W

    # 1) 链接解析：各种粘贴形式都要能取到 id
    cases = [
        ('https://steamcommunity.com/sharedfiles/filedetails/?id=2169028256',
         '2169028256'),
        ('https://steamcommunity.com/workshop/filedetails/?id=123&searchtext=x',
         '123'),
        ('steam://url/CommunityFilePage/3760000001', '3760000001'),
        ('  3760000001  ', '3760000001'),
        ('看这个 https://steamcommunity.com/sharedfiles/filedetails/?id=987654321 不错',
         '987654321'),
        ('hello world', ''),
        ('', ''),
    ]
    for text, want in cases:
        got = W.extract_file_id(text)
        assert got == want, f'链接解析错误: {text!r} -> {got!r} (期望 {want!r})'

    # 2) BBCode 清理：不留标签、块级要换行、不误删数学比较
    bb = ('[h1]Title[/h1][b]Bold[/b][list][*]A[*]B[/list][hr]'
          '[url=https://e.com]Site[/url][img]https://x/y.png[/img]'
          '&amp; &lt;b&gt;x&lt;/b&gt; [quote=a]q[/quote] 1 < 2 > 0')
    out = W.clean_bbcode(bb)
    assert '[' not in out and ']' not in out, f'仍有 BBCode 残留: {out}'
    assert 'TitleBold' not in out, f'块级标签未换行: {out}'
    assert '- A' in out and '- B' in out, f'列表未转成项目符号: {out}'
    assert 'Site' in out and 'https://e.com' not in out, f'链接文本处理错误: {out}'
    assert '1 < 2 > 0' in out, f'数学比较被误删: {out}'
    assert '（图片）' in out, f'图片占位缺失: {out}'

    # 3) 字段规整 + 上下文组装：数字要原样出现
    d = W._normalize({
        'publishedfileid': '3760000001', 'title': 'Ultimate Lights',
        'description': '[b]Better lighting[/b]', 'creator': '7656119',
        'consumer_app_id': 730, 'banned': 0, 'file_size': 12345678,
        'subscriptions': 12345, 'favorited': 860, 'views': 47000,
        'time_created': 1594994964, 'time_updated': 1730000000,
        'tags': [{'tag': '画质'}, {'tag': '单人'}]})
    ctx = '\n'.join(W.build_context(d))
    for token in ('Ultimate Lights', '730', '画质', '11.8 MB', '12345', '860',
                  '47000', 'Better lighting', '正常'):
        assert token in ctx, f'上下文缺少 {token}: {ctx}'
    assert '评论' not in ctx, '不应包含评论内容'

    # 4) 接口失败路径：非法 id 直接给中文错误，不发请求
    bad = W.fetch_details('abc')
    assert bad['ok'] is False and 'ID' in bad['error'], f'非法 id 未拦截: {bad}'

    # 5) 整条链路（mock 掉 AI 请求）：字段与 SECTIONS 必须一一对应
    captured = {}

    class _Resp:
        status_code = 200

        def json(self):
            body = {'title': 'Ultimate Lights', 'summary': '画质增强',
                    'type': '画质类', 'safety': '未发现明显风险',
                    'popularity': '热门且在维护', 'tips': ['备份存档'],
                    'verdict': '值得装'}
            return {'choices': [{'message': {'content': _json.dumps(
                body, ensure_ascii=False)}}], 'usage': {'total_tokens': 10}}

    def _fake_post(url, json=None, headers=None, timeout=None):
        captured['payload'] = json
        return _Resp()

    orig_post = W.requests.post
    try:
        W.requests.post = _fake_post
        r = W.analyze_detail(d, api_key='k', base_url='https://x/v1', model='m')
    finally:
        W.requests.post = orig_post

    assert r.get('ok') is True, f'分析链路失败: {r}'
    assert r.get('file_id') == '3760000001' and r.get('subscriptions') == 12345
    for key, _ in W.SECTIONS:
        assert key in r, f'结果缺少 SECTIONS 字段 {key}'
    prompt = captured['payload']['messages'][0]['content']
    assert '评论' in prompt and '禁止编造' in prompt, '提示词未禁止编造评论'

    # 6) 非 MOD 页面（截图/视频，无标题无描述）要明确拒绝
    empty = W._normalize({'publishedfileid': '1', 'title': '', 'description': ''})
    r2 = W.analyze_detail(empty, model='m')
    assert r2['ok'] is False and 'MOD' in r2['error'], f'空页面未拒绝: {r2}'

    # 7) 输入框能把链接转成 id，非法输入不放行
    from shiyi.ui.workshop_dialog import WorkshopIdDialog
    dlg = WorkshopIdDialog(None, initial='')
    dlg.input.setText('https://steamcommunity.com/sharedfiles/filedetails/?id=555000111')
    dlg._accept()
    assert dlg.file_id == '555000111', f'输入框解析错误: {dlg.file_id}'
    dlg2 = WorkshopIdDialog(None, initial='')
    dlg2.input.setText('随便一段话')
    dlg2._accept()
    assert dlg2.file_id == '', '非法输入不应放行'
    dlg.close()
    dlg2.close()

    print('[ok] 创意工坊分析：链接解析 / BBCode 清理 / 接口字段 / 无评论 / 字段对齐')


def check_config_migration():
    """老用户的 config.json 存着旧默认值（风险收起 / 译文展开），必须迁移一次，
    否则「风险默认展开」这项改动对老用户永远不生效。手动改过的不许覆盖。"""
    import json
    import tempfile

    from shiyi import config as C

    def load_with(cfg_dict):
        d = tempfile.mkdtemp()
        p = os.path.join(d, 'config.json')
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(cfg_dict, f, ensure_ascii=False)
        old = C.CONFIG_FILE
        C.CONFIG_FILE = p
        try:
            return C.load_config()
        finally:
            C.CONFIG_FILE = old

    # 全新安装：默认值直接生效
    assert C.DEFAULT_CONFIG['risk_collapsed'] is False, '风险面板应默认展开'
    assert C.DEFAULT_CONFIG['reading_collapsed'] is True, '译文汇总应默认收起'

    # 老配置（仍是旧默认值）→ 迁移成新默认值
    r = load_with({'risk_collapsed': True, 'reading_collapsed': False})
    assert r['risk_collapsed'] is False, '老配置未迁移：风险仍是收起的'
    assert r['reading_collapsed'] is True, '老配置未迁移：译文仍是展开的'
    assert r['ui_defaults_v'] == 2, '迁移后应写入版本号'

    # 用户主动改过的（v2）→ 尊重用户，不许回翻
    r = load_with({'risk_collapsed': True, 'reading_collapsed': False,
                   'ui_defaults_v': 2})
    assert r['risk_collapsed'] is True, '不应覆盖用户已保存的折叠偏好'
    assert r['reading_collapsed'] is False, '不应覆盖用户已保存的折叠偏好'

    print('[ok] 配置迁移：新默认值 / 老配置迁移一次 / 尊重用户已改偏好')


def check_cache_policy():
    """短命缓存：page / workshop 3 分钟过期，清空与退出只清这两个作用域。"""
    import time
    from shiyi import cache_policy, translate_cache

    try:
        translate_cache.clear()
        translate_cache.put('Rifle', '步枪', 'en', 'zh-CN', purpose='page')
        translate_cache.put('Mod', '模组', 'en', 'zh-CN', purpose='workshop')
        translate_cache.put('Alas', '唉', 'en', 'zh-CN', purpose='vn')
        assert translate_cache.count() == 3, '三个作用域应各写入一条'
        # 窗口内命中：省下的就是重复请求的额度
        assert translate_cache.get('Rifle', 'en', 'zh-CN', purpose='page') == '步枪'

        # 3 分钟到点：只清 page / workshop，vn 不动
        removed = cache_policy.sweep(now=time.time() + 181)
        assert removed == 2, f'应清掉 2 条短命条目，实际 {removed}'
        assert translate_cache.count(('vn',)) == 1, '视觉小说缓存不该被清扫'
        assert translate_cache.get('Rifle', 'en', 'zh-CN', purpose='page') is None

        # 点「清空」：只清当前用途
        translate_cache.put('Rifle', '步枪', 'en', 'zh-CN', purpose='page')
        translate_cache.put('Mod', '模组', 'en', 'zh-CN', purpose='workshop')
        cache_policy.flush(('page',))
        assert translate_cache.count(('page',)) == 0
        assert translate_cache.count(('workshop',)) == 1

        # 退出清理：短命全清，vn 保留
        cache_policy.flush_on_exit()
        assert translate_cache.count(cache_policy.EPHEMERAL_PURPOSES) == 0
        assert translate_cache.get('Alas', 'en', 'zh-CN', purpose='vn') == '唉'

        # 定时器：每 3 分钟一次
        assert cache_policy.SWEEP_INTERVAL_MS == 180000
        janitor = cache_policy.CacheJanitor()
        assert janitor.interval() == 180000
        print('[ok] 短命缓存：3 分钟过期 / 清空与退出只清 page+workshop / vn 长期保留')
    finally:
        translate_cache.clear()


if __name__ == '__main__':
    check_worker_early_return_emits_batch_done()
    check_single_shot_keeps_translation()
    check_glossary_word_boundary()
    check_ball_signals_and_reading_page()
    check_reading_passthrough()
    check_loading_spinner()
    check_collapse_toggle()
    check_api_stats()
    check_purpose_and_workshop()
    check_api_key_prompt()
    check_quit_button()
    check_clear_chip()
    check_workshop_api()
    check_config_migration()
    check_cache_policy()
    _translate_cache.set_db_path(_CACHE_DB_KEEP)
    print('OFFLINE_CHECKS_OK')
