"""配置管理：路径常量、配置读写、游戏词典读写"""

import os
import sys
import json
import copy

# ============================================================
# 路径常量
# ============================================================
# 源码运行：项目根 = 包目录的上一级。
# PyInstaller 打包后：可写根 = exe 所在目录（config/缓存放这里，用户看得见、重装不丢），
#                    只读资源根 = sys._MEIPASS（onedir 下即 _internal）。

_IS_FROZEN = bool(getattr(sys, 'frozen', False))

if _IS_FROZEN:
    PROJECT_ROOT = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = getattr(sys, '_MEIPASS', PROJECT_ROOT)
    PACKAGE_DIR = os.path.join(RES_DIR, 'shiyi')
else:
    PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
    PROJECT_ROOT = os.path.dirname(PACKAGE_DIR)
    RES_DIR = PROJECT_ROOT

DATA_DIR = os.path.join(PROJECT_ROOT, 'data')

CONFIG_FILE = os.path.join(PROJECT_ROOT, 'config.json')
# 词典分「只读默认」和「用户可写」两份：
#   · DEFAULT_DICT_FILE —— 随包分发的只读资源（打包后在 _MEIPASS 里，不可写）
#   · USER_DICT_FILE    —— 用户自己的词典，放在可写根（exe 同级 / 项目根）
# 打包版如果往 _MEIPASS 写词典，重启就没了（临时目录被清），所以必须分开。
DEFAULT_DICT_FILE = os.path.join(RES_DIR, 'data', 'game_dict.json')
USER_DICT_FILE = os.path.join(PROJECT_ROOT, 'data', 'game_dict.json')

# ============================================================
# 预设配置（常规页：性能 / 综合 / 精细）
# ============================================================
# 性能：最快翻译，降低 OCR 负载，放宽容差，牺牲少量准确度
# 综合：平衡速度与准确度（默认值）
# 精细：最高准确度，高分辨率 OCR，严格合并与画面检测
PRESETS = {
    'fast': {
        'preset': 'fast',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 1,
        'dirty_block_size': 48,
        'dirty_threshold': 10,
        'multi_scale_detect_width': 480,
        'ocr_max_width': 960,
        'ocr_box_thresh': 65,
        'ocr_unclip_ratio': 15,
        'ocr_text_score': 40,
        'ocr_conf_threshold': 45,
        'ocr_max_width_subtitle': 640,
        'ocr_box_thresh_subtitle': 70,
        'ocr_unclip_ratio_subtitle': 12,
        'ocr_text_score_subtitle': 45,
        'subtitle_interval_ms': 150,
        'fullscreen_interval_ms': 250,
        'frame_hash_threshold': 6,
        'frame_confirm_frames': 2,
        'merge_rel_gap': 140,
        'merge_hard_cut_gap': 220,
        'merge_rel_indent': 170,
        'merge_size_diff': 50,
        'merge_x_overlap': 40,
    },
    'balanced': {
        'preset': 'balanced',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 2,
        'dirty_block_size': 32,
        'dirty_threshold': 8,
        'multi_scale_detect_width': 640,
        'ocr_max_width': 1152,
        'ocr_box_thresh': 55,
        'ocr_unclip_ratio': 18,
        'ocr_text_score': 45,
        'ocr_conf_threshold': 40,
        'ocr_max_width_subtitle': 800,
        'ocr_box_thresh_subtitle': 65,
        'ocr_unclip_ratio_subtitle': 15,
        'ocr_text_score_subtitle': 50,
        'subtitle_interval_ms': 200,
        'fullscreen_interval_ms': 350,
        'frame_hash_threshold': 4,
        'frame_confirm_frames': 2,
        'merge_rel_gap': 120,
        'merge_hard_cut_gap': 200,
        'merge_rel_indent': 150,
        'merge_size_diff': 40,
        'merge_x_overlap': 45,
    },
    'accurate': {
        'preset': 'accurate',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 3,
        'dirty_block_size': 24,
        'dirty_threshold': 5,
        'multi_scale_detect_width': 800,
        'ocr_max_width': 1280,
        'ocr_box_thresh': 45,
        'ocr_unclip_ratio': 20,
        'ocr_text_score': 50,
        'ocr_conf_threshold': 35,
        'ocr_max_width_subtitle': 960,
        'ocr_box_thresh_subtitle': 55,
        'ocr_unclip_ratio_subtitle': 18,
        'ocr_text_score_subtitle': 55,
        'subtitle_interval_ms': 300,
        'fullscreen_interval_ms': 500,
        'frame_hash_threshold': 3,
        'frame_confirm_frames': 3,
        'merge_rel_gap': 100,
        'merge_hard_cut_gap': 180,
        'merge_rel_indent': 130,
        'merge_size_diff': 30,
        'merge_x_overlap': 50,
    },
}

DEFAULT_CONFIG = {
    # 界面语言与首次启动标记
    'language': 'zh',                # 软件界面语言: 'zh' | 'en'
    'first_run_completed': False,   # 是否完成首次引导（True 后不再自动弹出）
    'manual_opened': False,         # 是否已自动打开过「使用说明.html」（True 后不再自动弹）
    # 首次开始翻译时推荐配置 API Key 的提示（选过「配置」或「免费」后置 True，永不再弹）
    'api_prompt_done': False,

    # 常规 - 预设
    'preset': 'balanced',

    # 常规 - 翻译用途
    # 'vn'   视觉小说：实时翻译，画面变化就自动翻译
    # 'page' 页面翻译：点按悬浮球，截屏一次翻译一次
    # 勾选「翻译 Steam 创意工坊」后用途固定为创意工坊（点按 + 翻译后可深度分析）
    'translation_purpose': 'page',
    'workshop_mode': False,
    # 上次深度分析用过的创意工坊物品 ID，作为输入框默认值，省得重复粘贴
    'workshop_last_id': '',

    # 翻译源
    'translation_source': 'baidu',
    'baidu': {'appid': '', 'secret': ''},
    'youdao': {'appid': '', 'secret': ''},
    'deepl': {'api_key': ''},
    'ai': {'base_url': '', 'api_key': '', 'model': ''},
    'src_lang': 'en',
    'dest_lang': 'zh-CN',
    'game_dict': {},

    # 性能 - 开关项
    'ocr_warmup': True,
    'frame_hash': True,
    'dyn_interval': True,
    'filter_url_meaningless': True,

    # 性能 - 黄金级引擎
    'capture_engine': 'dxgi',           # 截图引擎: 'dxgi' | 'mss'
    'enable_cache': True,              # 翻译结果 SQLite 缓存
    'enable_incremental_ocr': True,    # 增量 OCR（脏矩形）
    'enable_multi_scale': True,        # 多尺度 OCR（小字体增强）
    'enable_temporal_filter': True,    # 时空滤波（连续帧确认）
    'temporal_confirm_frames': 2,      # 时空滤波确认帧数
    'dirty_block_size': 32,            # 脏矩形网格大小
    'dirty_threshold': 8,              # 脏矩形 MAD 阈值
    'multi_scale_detect_width': 640,  # 多尺度检测阶段宽度

    # 性能 - OCR 全屏参数
    'ocr_max_width': 1152,
    'ocr_box_thresh': 55,
    'ocr_unclip_ratio': 18,
    'ocr_text_score': 45,
    'ocr_conf_threshold': 40,

    # 性能 - OCR 字幕参数
    'ocr_max_width_subtitle': 800,
    'ocr_box_thresh_subtitle': 65,
    'ocr_unclip_ratio_subtitle': 15,
    'ocr_text_score_subtitle': 50,

    # 性能 - 循环速度
    'subtitle_interval_ms': 200,
    'fullscreen_interval_ms': 350,
    'frame_hash_threshold': 4,
    'frame_confirm_frames': 2,

    # 性能 - 段落合并
    'merge_rel_gap': 120,
    'merge_hard_cut_gap': 200,
    'merge_rel_indent': 150,
    'merge_size_diff': 40,
    'merge_x_overlap': 45,

    # 界面 - 弹层样式
    'match_original_font': True,
    'overlay_opacity': 85,
    'font_scale': 72,
    'overlay_border_radius': 5,
    'overlay_pad_x': 14,
    'overlay_pad_y': 12,
    'overlay_min_gap': 4,
    'overlay_pos_tolerance': 30,

    # 病毒 MOD 风险提示（屏幕右侧面板）
    'risk_panel': True,
    'risk_ai': True,
    'risk_collapsed': False,      # 病毒风险默认展开（一有结果就直接显示，不用再点箭头）

    # 界面 - 一页式译文汇总
    'reading_font_size': 12,      # 汇总页字号（9~16）
    'reading_panel_width': 560,   # 汇总页宽度（px）
    'reading_passthrough': True,  # 汇总页鼠标穿透（不挡 Steam 操作）
    'reading_opaque_background': False,  # 汇总页深蓝实底（关掉为深蓝半透明，与风险面板同色）
    # 防截屏：默认保持原行为（浮层不进截图/录屏），可在译文页一键关闭
    'capture_exclusion': True,
    'reading_collapsed': True,    # 译文汇总默认收起（左侧细长条箭头）

    # 界面默认值版本号：用来把新的默认值推给老用户一次（见 load_config）
    'ui_defaults_v': 2,

    # 选区模式 - 一句话模式
    'sentence_mode': False,
}

# ============================================================
# 配置读写
# ============================================================


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
                merged = copy.deepcopy(DEFAULT_CONFIG)
                for k, v in cfg.items():
                    if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
                        merged[k].update(v)
                    else:
                        merged[k] = v
                # 老用户兼容：config.json 存在但没有 first_run_completed 字段，
                # 说明之前已使用过，自动标记为已完成，避免每次启动都弹引导
                if 'first_run_completed' not in cfg:
                    merged['first_run_completed'] = True
                # 老用户兼容：没有 language 字段时默认中文
                if 'language' not in cfg:
                    merged['language'] = 'zh'
                # 界面默认值迁移：折叠状态是持久化的，老用户的 config.json 里
                # 存着旧默认值（风险收起 / 译文展开），不迁移的话新默认值永远
                # 不生效。只翻转「仍等于旧默认值」的项，用户手动改过的不动。
                if int(cfg.get('ui_defaults_v', 0) or 0) < 2:
                    if merged.get('risk_collapsed') is True:
                        merged['risk_collapsed'] = False
                    if merged.get('reading_collapsed') is False:
                        merged['reading_collapsed'] = True
                    merged['ui_defaults_v'] = 2
                return merged
        except Exception:
            pass
    return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg):
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def load_game_dict():
    """读游戏术语词典。

    先读用户自己的词典（可写根），没有再读随包分发的默认词典。
    两者内容合并：默认词典是随包的，用户词典覆盖同名条目。
    """
    merged = {}
    for path in (DEFAULT_DICT_FILE, USER_DICT_FILE):
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged.update(data)
        except Exception:
            pass
    return merged


def save_game_dict(d):
    """写游戏术语词典。

    只写用户可写的那份（打包版即 exe 同级的 data/），绝不写随包资源 ——
    _MEIPASS 是 PyInstaller 的临时解压目录，写进去重启就没了。
    """
    os.makedirs(os.path.dirname(USER_DICT_FILE), exist_ok=True)
    with open(USER_DICT_FILE, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


# ============================================================
# 全局状态
# ============================================================

config = load_config()
game_dict = load_game_dict()


def active_purpose():
    """当前翻译用途：'vn' | 'page' | 'workshop'。

    创意工坊开关优先级最高；其余用途只允许 vn / page，非法值回退页面翻译。
    这个函数是翻译提示词、风险分析和缓存作用域的统一入口。
    """
    if config.get('workshop_mode', False):
        return 'workshop'
    purpose = config.get('translation_purpose', 'page')
    return purpose if purpose in ('vn', 'page') else 'page'
