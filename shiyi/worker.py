"""后台翻译工作线程 - GPU DirectML 加速 OCR"""

import time
import hashlib
import re
import numpy as np
from concurrent.futures import as_completed

from PySide6.QtCore import QThread, Signal

from shiyi.translation import translate_one, translate_pool
from shiyi.capture import (get_window_rect, capture_fullscreen, capture_region,
                           capture_window, is_window_foreground, is_window_minimized)
from shiyi.config import config, active_purpose
from shiyi.mode_profile import should_run_risk_analysis
from shiyi.state import TranslationState

# 全局翻译状态实例（封装原模块级全局变量）
_state = TranslationState()

# 黄金级引擎
try:
    from shiyi.dxgi_capture import (
        is_available as _dxgi_available,
        capture_fullscreen_dxgi,
        capture_region_dxgi,
        compute_dirty_rects,
        merge_nearby_rects,
        warmup as _dxgi_warmup,
    )
    _HAS_DXGI = _dxgi_available()
except ImportError:
    _HAS_DXGI = False

try:
    from shiyi.translate_cache import get_batch as _cache_get_batch
    from shiyi.translate_cache import put_batch as _cache_put_batch
    from shiyi.translate_cache import clear as _cache_clear
    _HAS_CACHE = True
except ImportError:
    _HAS_CACHE = False

try:
    from shiyi.ocr_advanced import multi_scale_ocr, temporal_filter, reset_temporal_filter
    _HAS_ADV_OCR = True
except ImportError:
    _HAS_ADV_OCR = False

# 语言字符判定（反向过滤）
_re_chinese = re.compile(r'[\u4E00-\u9FFF]')
_re_english = re.compile(r'[a-zA-Z]')
_re_japanese = re.compile(r'[\u3040-\u309F\u30A0-\u30FF]')
_re_korean = re.compile(r'[\uAC00-\uD7AF\u1100-\u11FF]')

# 拉丁字母系语言：字符集完全相同，彼此无法靠脚本区分
_LATIN_LANGS = ('en', 'fr', 'de', 'es')


def _patch_ort_for_cpu():
    """Monkey-patch RapidOCR 的 OrtInferSession 以优化 CPU 推理

    重要发现：DirectML 在 RapidOCR 的小模型上反而比 CPU 慢 10 倍
    (CPU 1.2s vs DML 10s)，因此默认禁用 DirectML，用纯 CPU + 多线程优化。
    用户可在 config.json 中设置 'use_directml': True 强制启用 DML。
    """
    try:
        from rapidocr_onnxruntime import utils as rapid_utils
        from onnxruntime import InferenceSession, SessionOptions, GraphOptimizationLevel, get_available_providers

        avail_providers = get_available_providers()
        # 仅当用户显式要求且 DML 可用时才用 DML
        use_dml = config.get('use_directml', False) and 'DmlExecutionProvider' in avail_providers

        _OrigSession = rapid_utils.OrtInferSession

        class _OptimizedSession:
            """优化推理会话：默认纯 CPU 多线程，可选 DML"""

            def __init__(self, cfg):
                sess_opt = SessionOptions()
                sess_opt.log_severity_level = 4
                sess_opt.graph_optimization_level = GraphOptimizationLevel.ORT_ENABLE_ALL

                if use_dml:
                    # DirectML 路径（默认禁用，因实测更慢）
                    sess_opt.enable_cpu_mem_arena = False
                    EP_list = [
                        ('DmlExecutionProvider', {}),
                        ('CPUExecutionProvider', {'arena_extend_strategy': 'kSameAsRequested'}),
                    ]
                else:
                    # CPU 路径：启用内存池 + 自动线程数（用满所有核心）
                    sess_opt.enable_cpu_mem_arena = True
                    sess_opt.intra_op_num_threads = 0  # 0 = 自动用所有 CPU 核心
                    EP_list = ['CPUExecutionProvider']

                self._verify_model(cfg['model_path'])
                self.session = InferenceSession(
                    cfg['model_path'],
                    sess_options=sess_opt,
                    providers=EP_list,
                )

            def __call__(self, input_content: np.ndarray) -> np.ndarray:
                input_dict = dict(zip(self.get_input_names(), [input_content]))
                return self.session.run(self.get_output_names(), input_dict)

            def get_input_names(self):
                return [v.name for v in self.session.get_inputs()]

            def get_output_names(self):
                return [v.name for v in self.session.get_outputs()]

            def get_character_list(self, key: str = 'character'):
                return self.meta_dict[key].splitlines()

            def have_key(self, key: str = 'character') -> bool:
                self.meta_dict = self.session.get_modelmeta().custom_metadata_map
                return key in self.meta_dict.keys()

            @staticmethod
            def _verify_model(model_path):
                _OrigSession._verify_model(model_path)

        rapid_utils.OrtInferSession = _OptimizedSession
        return True
    except Exception as e:
        print(f'[OCR] Session patch 失败: {e}')
        return False


# 模块加载时立刻 patch（默认 CPU 优化）
_patch_success = _patch_ort_for_cpu()


def _count_scripts(text):
    """按书写体系统计字符数。

    中日共用 U+4E00–U+9FFF 汉字码位，光看码位分不出「日本語の漢字」和
    「中文汉字」——所以汉字单独统计，由调用方结合假名等上下文判断归属。
    """
    return {
        'han': len(_re_chinese.findall(text)),
        'kana': len(_re_japanese.findall(text)),
        'latin': len(_re_english.findall(text)),
        'hangul': len(_re_korean.findall(text)),
    }


def _is_already_dest(text, src_lang, dest_lang, kana_hint):
    """文本是否已经就是目标语言（不需要翻译）。

    「已经译好」的判断依赖目标语言的书写体系是否独占：

      · zh-CN 与 ja 共用汉字码位，靠「假名」消歧：本行有假名、整屏有假名、
        或用户明确指定源语言是日文时，汉字都算日文，不能当成中文跳过；
      · ja 的假名、ko 的谚文是独占体系，出现即判定为已是目标语言；
      · 拉丁字母系（en/fr/de/es）内部无法区分：源语言是另一个拉丁语言时
        一律翻译（否则 en→fr 永远翻不了），源语言是 auto 时保守跳过。
    """
    counts = _count_scripts(text)
    total = len(text)
    threshold = max(1, total * 0.3)

    if dest_lang == 'zh-CN':
        ja_ish = (counts['kana'] > 0 or kana_hint is True or src_lang == 'ja')
        return (counts['han'] > 0 and counts['kana'] == 0 and not ja_ish
                and counts['han'] >= threshold)
    if dest_lang == 'ja':
        return counts['kana'] > 0 and counts['kana'] >= threshold
    if dest_lang == 'ko':
        return counts['hangul'] > 0 and counts['hangul'] >= threshold
    if dest_lang in _LATIN_LANGS:
        if src_lang == 'auto' or src_lang == dest_lang:
            return counts['latin'] > 0 and counts['latin'] >= threshold
        return False
    return False


def _count_src_chars(text, src_lang, counts):
    """文本里属于源语言的字符数（用于「像不像源语言」的判断）。"""
    if src_lang == 'ja':
        # 日文大量使用汉字，源语言计数必须包含汉字
        return counts['kana'] + counts['han']
    if src_lang == 'zh-CN':
        # 含假名的行是日文，不算中文
        return 0 if counts['kana'] else counts['han']
    if src_lang == 'ko':
        return counts['hangul']
    if src_lang in _LATIN_LANGS:
        return counts['latin']
    return len(text)


def _is_url_or_meaningless(text):
    """判断是否为 URL、路径、代码片段等无需翻译的内容"""
    if not text:
        return True
    t = text.strip()
    if not t:
        return True
    # URL（http/https/ftp/www）
    if re.match(r'^(https?|ftp|file)://', t, re.IGNORECASE):
        return True
    if re.match(r'^www\.', t, re.IGNORECASE):
        return True
    # 域名（如 example.com / sub.example.co.jp）
    if re.match(r'^[\w-]+(\.[\w-]+)+\w$', t) and '.' in t:
        return True
    # 文件路径（含 / 或 \ 且有扩展名）
    if re.search(r'[\w]+\.[a-z]{2,4}$', t) and ('/' in t or '\\' in t):
        return True
    # 纯邮箱
    if re.match(r'^[\w.+-]+@[\w-]+\.[\w.-]+$', t):
        return True
    # 纯代码符号（如 ===, ---, ###, >>>, 代码片段）
    if re.match(r'^[=\-#*<>{}()\[\]|/\\~`!@#$%^&+]{2,}$', t):
        return True
    # 纯数字 + 特殊符号（如版本号 1.2.3, 时间 12:30, 电话）
    if re.match(r'^[\d\.\-:/\s]+$', t) and not re.search(r'[a-zA-Z\u4e00-\u9fff]', t):
        return True
    # 纯单个字符或极短无意义符号
    if len(t) == 1 and not (t.isalpha() or '\u4e00' <= t <= '\u9fff'):
        return True
    # 下划线连接的代码标识符（如 user_name, api_key）
    if '_' in t and re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', t) and len(t) > 3:
        return True
    return False


def _should_translate(text, src_lang, dest_lang, kana_hint=None):
    """文本是否需要翻译。

    kana_hint：本屏其它文本是否出现过假名。用来消解中日汉字歧义 ——
    屏幕上有假名说明这屏是日文，其中纯汉字的行也是日文，不能当成中文跳过。
    """
    if not text or not text.strip():
        return False

    stripped = text.strip()
    total = len(stripped)
    if total < 2:
        return False

    # 过滤 URL、路径、代码、纯符号等无意义内容（可关闭）
    if config.get('filter_url_meaningless', True) and _is_url_or_meaningless(stripped):
        return False

    # 已经是目标语言 → 不翻译（省一次 API）
    if _is_already_dest(stripped, src_lang, dest_lang, kana_hint):
        return False

    # 源语言 == 目标语言：没有可翻的
    if src_lang == dest_lang:
        return False

    # 自动检测模式：只要不是目标语言就翻
    if src_lang == 'auto':
        return True

    # 源语言和目标语言的字符都没有：可能是符号 / 特殊文本，照常翻译
    counts = _count_scripts(stripped)
    src_count = _count_src_chars(stripped, src_lang, counts)
    if src_count == 0:
        return True

    src_ratio = src_count / total
    if src_ratio < 0.2 and src_count < 2:
        return False

    return True


def _should_emit(text, translated, dest_lang):
    """翻译结果是否值得画到屏幕上

    - 空结果不画
    - 与原文完全相同不画（专有名词保持原样即可，避免无意义遮挡）
    - 目标语言是中文但结果里一个汉字都没有，说明没翻译成功，不画
    """
    if not translated:
        return False
    if translated.strip() == text.strip():
        return False
    if dest_lang in ('zh-CN', 'zh', 'zh-TW', 'zh-HK'):
        if not re.search(r'[\u4e00-\u9fff]', translated):
            return False
    return True


def _texts_hash(texts):
    return hashlib.md5('|'.join(sorted(texts)).encode('utf-8')).hexdigest()


def dedupe_texts(texts):
    """按首次出现顺序去重。

    同一屏里经常出现完全相同的文本（同名按钮、重复菜单项、列表里的同款
    条目）。AI 批量翻译前先去重，只把不重复的段落交给模型，重复位置复用
    同一份译文——少花的正是这些重复 token。
    """
    return list(dict.fromkeys(texts))


def _texts_similarity(texts1, texts2):
    """计算两个文本列表的相似度（0-1），基于相同文本占比

    用于避免 OCR 微小差异（标点、空格、多/少字符）触发翻译刷新。
    返回交集大小 / 较大集合大小。
    """
    if not texts1 and not texts2:
        return 1.0
    if not texts1 or not texts2:
        return 0.0
    set1 = set(texts1)
    set2 = set(texts2)
    same = len(set1 & set2)
    return same / max(len(set1), len(set2))


def reset_dedup_state():
    """重置文本去重状态，在停止翻译时调用，避免下次启动误判"""
    _state.reset()
    if _HAS_ADV_OCR:
        reset_temporal_filter()


def prepare_single_capture():
    """一次性截屏前清理跨帧状态；保留 OCR 模型以复用预热结果。"""
    _state.prev_frame = None
    _state.prev_ocr_results = None
    _state.clear_dedup()
    if _HAS_ADV_OCR:
        try:
            reset_temporal_filter()
        except Exception:
            pass


def _merge_lines_into_paragraphs(boxes_texts):
    """将相邻多行文本合并为段落 - 自适应相对行距

    核心改进：用相对行距（line_gap / line_height）替代绝对像素阈值，
    适应不同字号场景（小字行距 8px vs 大字行距 30px）。

    合并条件（全部基于相对比值）：
      - 同列判定：x 重叠 ≥ 50%（双方）
      - 相对行距：line_gap / h_avg ∈ [-0.3, 1.2]（段落内行距通常 ≤ 1.2 倍行高）
      - 硬断阈值：line_gap / h_avg > 2.0（绝对段落分隔）
      - 字号差：≤ 40%
      - 左缩进差：≤ 行高 × 1.5（相对）
      - x 重叠二次检查：≥ 45%
      - 句末标点：前一行以 .!?。！？ 结尾且下一行非小写开头 → 断开
    """
    if len(boxes_texts) <= 1:
        return [(boxes_texts[0][0], boxes_texts[0][1], [0])] if boxes_texts else []

    # 计算每行信息
    lines = []
    for idx, (box, text) in enumerate(boxes_texts):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        x1, y1 = min(xs), min(ys)
        x2, y2 = max(xs), max(ys)
        lines.append({
            'idx': idx,
            'box': box,
            'text': text,
            'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
            'h': max(1, y2 - y1),  # 防止除0
            'w': max(1, x2 - x1),
        })

    # ========== 阶段1：按水平位置分区 ==========
    lines_by_x = sorted(lines, key=lambda l: l['x1'])
    n = len(lines_by_x)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        pi, pj = find(i), find(j)
        if pi != pj:
            parent[pi] = pj

    def _x_overlap_ratio(li, lj):
        overlap_x1 = max(li['x1'], lj['x1'])
        overlap_x2 = min(li['x2'], lj['x2'])
        overlap = max(0, overlap_x2 - overlap_x1)
        wi, wj = li['w'], lj['w']
        if wi <= 0 or wj <= 0:
            return 0.0
        return min(overlap / wi, overlap / wj)

    for i in range(n):
        for j in range(i + 1, n):
            li, lj = lines_by_x[i], lines_by_x[j]
            if _x_overlap_ratio(li, lj) >= 0.5:
                union(i, j)

    col_map = {}
    for i in range(n):
        root = find(i)
        col_map.setdefault(root, []).append(lines_by_x[i])
    columns = list(col_map.values())

    # ========== 阶段2：列内垂直合并（相对行距自适应） ==========
    def _text_compatible(t1, t2):
        if not t1 or not t2:
            return True
        def script_type(t):
            if any('\u4e00' <= c <= '\u9fff' for c in t):
                return 'cn'
            if any(c.isalpha() and ord(c) < 128 for c in t):
                return 'en'
            if any(c.isdigit() for c in t):
                return 'num'
            return 'other'
        s1, s2 = script_type(t1), script_type(t2)
        if s1 == 'num' and s2 == 'num':
            return False
        if s1 == 'num' or s2 == 'num':
            num_t = t1 if s1 == 'num' else t2
            return len(num_t.strip()) <= 3
        if s1 != s2:
            shorter = t1 if len(t1) <= len(t2) else t2
            return len(shorter.strip()) <= 2
        return True

    def _ends_with_sentence(text):
        t = text.strip()
        return bool(t) and t[-1] in '.!?。！？；;…—'

    def _starts_lowercase(text):
        t = text.lstrip()
        return bool(t) and 'a' <= t[0] <= 'z'

    result = []
    for col in columns:
        col.sort(key=lambda l: (l['y1'], l['x1']))

        merged = []
        current_group = [col[0]]
        for line in col[1:]:
            prev = current_group[-1]
            h_avg = (prev['h'] + line['h']) / 2
            line_gap = line['y1'] - prev['y2']
            # 相对行距：line_gap / h_avg
            rel_gap = line_gap / h_avg if h_avg > 0 else 999
            size_diff = abs(line['h'] - prev['h']) / max(1, h_avg)
            # 相对左缩进差：indent_diff / h_avg
            indent_diff = abs(line['x1'] - prev['x1'])
            rel_indent = indent_diff / h_avg if h_avg > 0 else 999
            x_overlap = _x_overlap_ratio(prev, line)

            text_ok = _text_compatible(prev['text'], line['text'])
            paragraph_break_by_punct = (
                _ends_with_sentence(prev['text'])
                and not _starts_lowercase(line['text'])
            )

            # 相对行距合并条件（从 config 读取阈值，滑块存整数需转换）
            rel_gap_max = _to_float(config.get('merge_rel_gap', 120), 100, 1.2)
            rel_gap_hard_cut = _to_float(config.get('merge_hard_cut_gap', 200), 100, 2.0)
            rel_indent_max = _to_float(config.get('merge_rel_indent', 150), 100, 1.5)
            size_diff_max = _to_float(config.get('merge_size_diff', 40), 100, 0.4)
            x_overlap_min = _to_float(config.get('merge_x_overlap', 45), 100, 0.45)

            same_paragraph = (
                -0.3 <= rel_gap <= rel_gap_max
                and rel_indent <= rel_indent_max
                and size_diff <= size_diff_max
                and x_overlap >= x_overlap_min
                and text_ok
                and not paragraph_break_by_punct
            )
            # 绝对硬断：行距超过硬断阈值
            if rel_gap > rel_gap_hard_cut:
                same_paragraph = False

            if same_paragraph:
                current_group.append(line)
            else:
                merged.append(current_group)
                current_group = [line]
        if current_group:
            merged.append(current_group)

        # 将合并组转为输出格式
        for group in merged:
            if len(group) == 1:
                l = group[0]
                result.append((l['box'], l['text'], [l['idx']]))
            else:
                x1 = min(l['x1'] for l in group)
                y1 = min(l['y1'] for l in group)
                y2 = max(l['y2'] for l in group)
                x2 = max(l['x2'] for l in group)
                merged_box = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
                parts = []
                for i, l in enumerate(group):
                    t = l['text'].strip()
                    if not t:
                        continue
                    if i == 0:
                        parts.append(t)
                    else:
                        prev_t = parts[-1]
                        if prev_t and t and (prev_t[-1].isalnum() and t[0].isalnum()):
                            parts.append(' ' + t)
                        else:
                            parts.append(t)
                merged_text = ''.join(parts)
                indices = [l['idx'] for l in group]
                result.append((merged_box, merged_text, indices))

    result.sort(key=lambda r: (r[0][0][1], r[0][0][0]))
    return result


def _get_ocr():
    if _state.ocr_model is None:
        from rapidocr_onnxruntime import RapidOCR
        _state.ocr_model = RapidOCR(
            print_verbose=False,
        )
        model = _state.ocr_model
        try:
            # 关闭方向分类（屏幕文字基本不旋转，省 ~30% 时间）
            model.use_cls = False
        except Exception:
            pass
        try:
            if hasattr(model, 'text_recognizer'):
                model.text_recognizer.rec_batch_num = 32
        except Exception:
            pass
    return _state.ocr_model


def _to_float(val, divisor, default):
    """将 config 中的值转为浮点数

    滑块存整数（如 55 代表 0.55），config.json 可能存小数（0.55）。
    - 若值 > 1：认为是滑块整数，除以 divisor
    - 若值 <= 1：直接使用
    """
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    if v > 1:
        return v / divisor
    return v


def _ocr_kwargs(mode='fullscreen'):
    """OCR 参数：从 config 读取，根据模式选择字幕/全屏参数集

    滑块存储为整数（如 55 → 0.55），需做转换。
    """
    if mode in ('region', 'window'):
        return dict(
            box_thresh=_to_float(config.get('ocr_box_thresh_subtitle', 65), 100, 0.65),
            unclip_ratio=_to_float(config.get('ocr_unclip_ratio_subtitle', 15), 10, 1.5),
            text_score=_to_float(config.get('ocr_text_score_subtitle', 50), 100, 0.5),
        )
    return dict(
        box_thresh=_to_float(config.get('ocr_box_thresh', 55), 100, 0.55),
        unclip_ratio=_to_float(config.get('ocr_unclip_ratio', 18), 10, 1.8),
        text_score=_to_float(config.get('ocr_text_score', 45), 100, 0.45),
    )


def _ocr_max_width(mode='fullscreen'):
    """根据模式返回 OCR 最大宽度（从 config 读取）"""
    if mode in ('region', 'window'):
        return int(config.get('ocr_max_width_subtitle', 800))
    return int(config.get('ocr_max_width', 1152))


class TranslationWorker(QThread):
    result_ready = Signal(list, str)
    batch_start = Signal(int)
    finished_status = Signal(str)
    finished_error = Signal(str)
    batch_done = Signal()
    overlay_geometry = Signal(int, int, int, int)
    progress = Signal(int, int)
    skipped = Signal()
    risk_ready = Signal(object)

    def __init__(self, src_lang, dest_lang, mode='fullscreen',
                 target_hwnd=None, region=None, provider=None, parent=None,
                 single_shot=False):
        super().__init__(parent)
        self.src_lang = src_lang
        self.dest_lang = dest_lang
        self.mode = mode
        self.target_hwnd = target_hwnd
        self.region = region
        self.provider = provider
        # 点按翻译：一次点击只截一帧，不能要求连续帧确认（见 3.3 节）
        self.single_shot = single_shot
        self._abort = False

    def run(self):
        start_time = time.time()
        # 本次翻译的用途快照：提示词、缓存作用域、风险分析都以此为准。
        # 用户在设置里切用途时会先 stop_translation()，不会中途换模式。
        purpose = active_purpose()
        # 病毒 MOD 风险分析只属于创意工坊；页面/视觉小说模式不跑规则、
        # 也不发 AI 复核，避免白白消耗额度并在屏幕上弹出无关风险面板。
        risk_enabled = should_run_risk_analysis(
            purpose, config.get('risk_panel', True))
        # AI 译文按用途隔离缓存；其他翻译源的输出与提示词无关，继续共用。
        cache_purpose = purpose if self.provider == 'ai' else None

        def _finish(status=None):
            """统一收尾：无论是否真的翻译，都要通知 UI 解除忙碌状态。"""
            if status:
                self.finished_status.emit(status)
            self.batch_done.emit()

        try:
            # === 0. DXGI 预热（避免首帧 None 返回）===
            if _HAS_DXGI:
                _dxgi_warmup()

            # === 1. 截图（DXGI 优先，回退 mss）===
            use_dxgi = _HAS_DXGI and config.get('capture_engine', 'dxgi') == 'dxgi'

            if self.mode == 'window' and self.target_hwnd:
                if is_window_minimized(self.target_hwnd):
                    self.finished_error.emit('目标窗口已最小化，请先还原窗口')
                    return
                x, y, w, h = get_window_rect(self.target_hwnd)
                if w <= 0 or h <= 0:
                    self.finished_error.emit('目标窗口不可用')
                    return
                self.overlay_geometry.emit(x, y, w, h)
                # 直接用 PrintWindow 抓窗口内容：即使窗口被遮挡/失去焦点也能拿到
                # 正确画面，而且不会把覆盖层截进去；速度也比全屏 DXGI 快。
                img = capture_window(self.target_hwnd)
                if img is None and use_dxgi and is_window_foreground(self.target_hwnd):
                    img = capture_region_dxgi(x, y, w, h)
                if img is None:
                    img = capture_region(x, y, w, h)
                offset_x, offset_y = x, y

            elif self.mode == 'region' and self.region:
                x, y, w, h = self.region
                self.overlay_geometry.emit(x, y, w, h)
                img = None
                if use_dxgi:
                    img = capture_region_dxgi(x, y, w, h)
                if img is None:
                    img = capture_region(x, y, w, h)
                offset_x, offset_y = x, y

            else:
                img = None
                if use_dxgi:
                    img = capture_fullscreen_dxgi()
                if img is None:
                    img = capture_fullscreen()
                offset_x, offset_y = 0, 0

            if self._abort:
                return

            # === 1.5 增量 OCR：帧差检测 + 真增量识别 ===
            prev_frame = _state.prev_frame
            prev_ocr_results = _state.prev_ocr_results
            incremental_active = (config.get('enable_incremental_ocr', True) and _HAS_DXGI
                                  and self.mode == 'fullscreen' and prev_frame is not None)

            dirty_rects = []
            if incremental_active:
                if prev_frame.shape != img.shape:
                    # 尺寸变了（切模式 / 改分辨率 / 换显示器）：
                    # 不能当成「画面无变化」——那样 prev_frame 永远更新不上，
                    # 之后每一帧都被判成无变化，翻译彻底卡死。
                    # 尺寸不一致时本轮直接放弃增量，走全屏 OCR。
                    incremental_active = False
                    _state.prev_ocr_results = None
                else:
                    block_size = config.get('dirty_block_size', 32)
                    threshold = config.get('dirty_threshold', 8)
                    dirty_rects = compute_dirty_rects(prev_frame, img, block_size, threshold)
                    if not dirty_rects:
                        _finish('画面无变化，跳过 OCR')
                        return

            # 保存当前帧用于下一轮差分
            _state.prev_frame = img.copy()

            if self._abort:
                return

            # === 2. OCR 识别 ===
            self.finished_status.emit('OCR 识别中...')
            ocr_model = _get_ocr()
            ocr_kwargs = _ocr_kwargs(self.mode)

            # 判断是否走增量 OCR：脏区域占比 < 50% 才划算
            h_img, w_img = img.shape[:2]
            total_area = h_img * w_img
            dirty_area = sum(r[2] * r[3] for r in dirty_rects)
            use_incremental = (incremental_active and dirty_rects
                               and dirty_area < total_area * 0.5
                               and prev_ocr_results is not None)

            if use_incremental:
                # === 真增量 OCR：只对脏区域裁剪跑 OCR ===
                # 合并相近脏矩形，避免对零碎小区域单独跑 OCR
                merged = merge_nearby_rects(dirty_rects, gap=80)
                # 限制最多处理 8 个区域，过多则退化为全屏
                if len(merged) > 8:
                    use_incremental = False
                else:
                    new_results = []  # 仅脏区域的新 OCR 结果
                    import cv2
                    max_width = _ocr_max_width(self.mode)
                    for (rx, ry, rw, rh) in merged:
                        # 边界保护
                        rx = max(0, int(rx)); ry = max(0, int(ry))
                        rw = max(1, int(rw)); rh = max(1, int(rh))
                        if rx + rw > w_img: rw = w_img - rx
                        if ry + rh > h_img: rh = h_img - ry
                        if rw < 8 or rh < 8:
                            continue
                        # 裁剪脏区域
                        crop = img[ry:ry+rh, rx:rx+rw]
                        # 区域内缩放
                        c_scale = 1.0
                        if rw > max_width:
                            c_scale = max_width / rw
                            crop = cv2.resize(crop, (int(rw * c_scale), int(rh * c_scale)),
                                              interpolation=cv2.INTER_AREA)
                        if not crop.flags['C_CONTIGUOUS']:
                            crop = np.ascontiguousarray(crop)
                        sub_result, _ = ocr_model(crop, **ocr_kwargs)
                        if sub_result:
                            for item in sub_result:
                                if not item or len(item) < 2:
                                    continue
                                box, text = item[0], item[1]
                                conf = item[2] if len(item) >= 3 else 1.0
                                # box 坐标映射回原图：加上区域偏移并除以缩放
                                mapped_box = [[p[0] / c_scale + rx, p[1] / c_scale + ry]
                                              for p in box]
                                new_results.append((mapped_box, text, conf))

                    # 合并：保留上一帧结果中"不在任何脏矩形内"的条目
                    result = []
                    if prev_ocr_results:
                        for item in prev_ocr_results:
                            if not item or len(item) < 2:
                                continue
                            box = item[0]
                            # 取框中心点判断是否在脏区域内
                            cx = sum(p[0] for p in box) / len(box)
                            cy = sum(p[1] for p in box) / len(box)
                            in_dirty = False
                            for (rx, ry, rw, rh) in merged:
                                if rx <= cx <= rx + rw and ry <= cy <= ry + rh:
                                    in_dirty = True
                                    break
                            if not in_dirty:
                                result.append(item)
                    # 加上脏区域的新结果
                    result.extend(new_results)
                    # 多尺度模式下 scale=1.0（box 已是原图坐标）
                    scale = 1.0
            else:
                # === 全屏 OCR（无增量或脏区域过大时退化）===
                # 多尺度 OCR：低分辨率检测 + 局部高分辨率识别
                scale = 1.0  # 多尺度模式下 box 已映射回原图，scale=1.0
                if config.get('enable_multi_scale', True) and _HAS_ADV_OCR:
                    detect_w = config.get('multi_scale_detect_width', 640)
                    ms_results = multi_scale_ocr(ocr_model, img, ocr_kwargs,
                                                 detect_width=detect_w)
                    # 转换为 RapidOCR 兼容格式
                    result = []
                    for box, text, conf in ms_results:
                        result.append((box, text, conf))
                else:
                    # 标准 OCR
                    max_width = _ocr_max_width(self.mode)
                    h_img, w_img = img.shape[:2]
                    scale = 1.0
                    if w_img > max_width:
                        scale = max_width / w_img
                        new_w = max_width
                        new_h = int(h_img * scale)
                        import cv2
                        ocr_img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
                    else:
                        ocr_img = img
                    if not ocr_img.flags['C_CONTIGUOUS']:
                        ocr_img = np.ascontiguousarray(ocr_img)
                    result, _ = ocr_model(ocr_img, **ocr_kwargs)

            # 保存当前帧 OCR 结果供下一轮增量使用
            if incremental_active and result:
                _state.prev_ocr_results = [(item[0], item[1], item[2] if len(item) >= 3 else 1.0)
                                     for item in result if item and len(item) >= 2][:200]

            if self._abort:
                return

            # === 2.5 病毒 MOD 风险评估（仅创意工坊）===
            # 非创意工坊模式不做任何风险分析：规则评估虽然不花 API，
            # 但会在屏幕上弹出与当前任务无关的病毒面板，干扰阅读。
            ocr_texts = []
            rule_report = None
            if result and risk_enabled:
                ocr_texts = [item[1] for item in result
                             if item and len(item) >= 2 and item[1] and item[1].strip()]
                if ocr_texts:
                    try:
                        from shiyi.risk import analyze_texts
                        rule_report = analyze_texts(ocr_texts)
                        self.risk_ready.emit(rule_report)
                    except Exception as e:
                        print(f'[risk] 规则评估失败: {e}')

            # === 3. 过滤 ===
            seen_texts = set()
            to_translate = []
            raw_texts = []

            # 整屏是否出现过假名：用来消解中日汉字歧义。
            # 屏幕上出现假名说明这一屏是日文，其中「只有汉字、没有假名」的
            # 行也是日文（游戏里的专有名词、按钮常见），不能当成中文跳过。
            kana_hint = False
            if result and self.dest_lang in ('zh-CN', 'zh', 'zh-TW', 'zh-HK'):
                for item in result:
                    if item and len(item) >= 2 and item[1] and _re_japanese.search(item[1]):
                        kana_hint = True
                        break

            if result:
                for item in result:
                    if not item or len(item) < 2:
                        continue
                    box, text = item[0], item[1]
                    conf = item[2] if len(item) >= 3 else 1.0
                    try:
                        conf = float(conf)
                    except (TypeError, ValueError):
                        conf = 1.0
                    if not text or not text.strip():
                        continue
                    if conf < _to_float(config.get('ocr_conf_threshold', 40), 100, 0.4):
                        continue
                    if not _should_translate(text, self.src_lang, self.dest_lang,
                                             kana_hint=kana_hint):
                        continue
                    # 纯数字/符号（如 ★★★★★、(45,168)）和网址不需要翻译
                    if not any(ch.isalpha() for ch in text):
                        continue
                    if re.match(r'^(https?://|www\.)\S+$', text.strip()):
                        continue
                    text_key = text.strip()
                    if text_key in seen_texts:
                        continue
                    seen_texts.add(text_key)
                    raw_texts.append(text_key)
                    if scale != 1.0:
                        box = [[p[0] / scale, p[1] / scale] for p in box]
                    to_translate.append((box, text))

            if not to_translate:
                _finish('未检测到需翻译的文字')
                return

            # === 3.3 时空滤波：连续帧确认，过滤 OCR 抖动 ===
            # 点按模式每次只跑一帧，且点击前 prepare_single_capture() 已重置滤波状态；
            # 若仍要求连续 2 帧确认，文本永远无法确认，会出现「只有风险没有译文」。
            if (config.get('enable_temporal_filter', True) and _HAS_ADV_OCR
                    and not self.single_shot):
                min_frames = config.get('temporal_confirm_frames', 2)
                confirmed_texts = temporal_filter(raw_texts, min_frames)
                # 只保留确认的文本
                to_translate = [(b, t) for b, t in to_translate if t in confirmed_texts]
                raw_texts = [t for _, t in to_translate]
                if not to_translate:
                    _finish('等待文本稳定确认...')
                    return

            # === 3.5 合并相邻行成段落 ===
            if config.get('sentence_mode', False) and self.mode == 'region':
                # 一句话模式：选区内所有文本合并为一句，整体翻译
                all_texts = [t for _, t in to_translate]
                all_boxes = [b for b, _ in to_translate]
                xs = [p[0] for box in all_boxes for p in box]
                ys = [p[1] for box in all_boxes for p in box]
                merged_box = [[min(xs), min(ys)], [max(xs), min(ys)],
                              [max(xs), max(ys)], [min(xs), max(ys)]]
                merged_text = ' '.join(all_texts)
                to_translate = [(merged_box, merged_text)]
                merge_map = [(merged_text, list(range(len(all_texts))))]
                raw_texts = [merged_text]
            else:
                # 将同一段落的多行 OCR 结果合并，避免拆成碎片导致翻译不准
                merged = _merge_lines_into_paragraphs(to_translate)
                # 重构 to_translate 和 raw_texts
                to_translate = [(m_box, m_text) for m_box, m_text, _ in merged]
                # 记录每个合并项对应的原始索引（用于后续拆分显示）
                merge_map = [(m_text, orig_indices) for _, m_text, orig_indices in merged]
                raw_texts = [t for t, _ in merge_map]

            # === 4. 文本哈希去重 ===
            cur_texts_hash = _texts_hash(raw_texts)
            if cur_texts_hash == _state.last_texts_hash:
                _finish('内容无变化，跳过翻译')
                return

            if _state.last_texts and _texts_similarity(raw_texts, _state.last_texts) >= 0.85:
                _finish('内容相似，跳过翻译')
                return

            _state.last_texts_hash = cur_texts_hash
            _state.last_texts = raw_texts

            total = len(to_translate)
            self.batch_start.emit(total)
            self.finished_status.emit(f'翻译中 ({total} 段)...')

            # === 5. 翻译（带缓存）===
            texts_only = [t for _, t in to_translate]

            # 5.1 查询翻译缓存
            cached_translations = [None] * len(texts_only)
            missed_indices = list(range(len(texts_only)))
            if config.get('enable_cache', True) and _HAS_CACHE:
                try:
                    cached_translations, missed_indices = _cache_get_batch(
                        texts_only, self.src_lang, self.dest_lang,
                        purpose=cache_purpose, provider=self.provider)
                except Exception as e:
                    # 缓存库被占用 / 损坏时降级为「全部未命中」，翻译照常进行
                    print(f'[cache] 读取失败，按未命中处理: {e}')
                    cached_translations = [None] * len(texts_only)
                    missed_indices = list(range(len(texts_only)))

            # 5.2 先输出缓存命中的结果
            done = 0
            for i in range(len(to_translate)):
                if cached_translations[i] is not None:
                    if self._abort:
                        return
                    box, text = to_translate[i]
                    cached = cached_translations[i]
                    if _should_emit(text, cached, self.dest_lang):
                        screen_box = [[p[0] + offset_x, p[1] + offset_y] for p in box]
                        self.result_ready.emit(screen_box, cached)
                    done += 1
                    self.progress.emit(done, total)

            # 5.3 翻译未命中的部分
            missed_texts = [texts_only[i] for i in missed_indices]
            missed_boxes = [to_translate[i][0] for i in missed_indices]
            cache_writes_text = []
            cache_writes_trans = []

            if not missed_texts:
                # 全部命中缓存
                if self._abort:
                    return
                elapsed = time.time() - start_time
                _finish(f'完成 ({elapsed:.1f}s, 缓存命中)')
                return

            self.finished_status.emit(f'翻译中 ({len(missed_texts)}/{total} 段未缓存)...')

            if self.provider == 'ai':
                ai_cfg = config.get('ai', {})
                api_key = ai_cfg.get('api_key', '')
                base_url = ai_cfg.get('base_url', '')
                model = ai_cfg.get('model', '')

                if model and (api_key or 'deepseek' not in (base_url or '').lower()):
                    from shiyi.translation import translate_ai_batch
                    # 同一屏里常有重复文本（多个同名按钮、重复菜单项）：先按文本
                    # 去重再请求，只把不重复的交给模型，重复部分直接复用译文。
                    unique_texts = dedupe_texts(missed_texts)
                    self.finished_status.emit(f'AI 翻译中 ({len(unique_texts)} 段)...')
                    translated_unique = translate_ai_batch(
                        unique_texts, self.src_lang, self.dest_lang,
                        api_key=api_key, base_url=base_url, model=model,
                        purpose=purpose,
                    )
                    if translated_unique is None:
                        translated_unique = []
                        for t in unique_texts:
                            r = translate_one(t, self.src_lang, self.dest_lang, 'mymemory')
                            translated_unique.append(r if r else t)
                    ai_map = {u: r for u, r in zip(unique_texts, translated_unique) if r}

                    # 写入缓存 + 输出结果
                    for j, (idx, text) in enumerate(zip(missed_indices, missed_texts)):
                        if self._abort:
                            return
                        translated = ai_map.get(text, text)
                        box = missed_boxes[j]
                        screen_box = [[p[0] + offset_x, p[1] + offset_y] for p in box]
                        if _should_emit(text, translated, self.dest_lang):
                            self.result_ready.emit(screen_box, translated)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
                else:
                    for idx, text in zip(missed_indices, missed_texts):
                        if self._abort:
                            return
                        translated = translate_one(text, self.src_lang, self.dest_lang, 'mymemory')
                        box = missed_boxes[missed_indices.index(idx)]
                        screen_box = [[p[0] + offset_x, p[1] + offset_y] for p in box]
                        if _should_emit(text, translated, self.dest_lang):
                            self.result_ready.emit(screen_box, translated)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
            else:
                # 非AI翻译源：并行翻译未命中的
                futures = {}
                for j, (idx, text) in enumerate(zip(missed_indices, missed_texts)):
                    if self._abort:
                        return
                    fut = translate_pool.submit(
                        translate_one, text, self.src_lang, self.dest_lang, self.provider
                    )
                    futures[fut] = (j, idx, text, missed_boxes[j])

                try:
                    for fut in as_completed(futures, timeout=120):
                        if self._abort:
                            return
                        j, idx, text, box = futures[fut]
                        try:
                            translated = fut.result(timeout=5)
                        except Exception:
                            translated = text
                        screen_box = [[p[0] + offset_x, p[1] + offset_y] for p in box]
                        if _should_emit(text, translated, self.dest_lang):
                            self.result_ready.emit(screen_box, translated)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
                except TimeoutError:
                    for fut, (j, idx, text, box) in futures.items():
                        if not fut.done():
                            if self._abort:
                                return
                            # 超时未翻译的保留原文，不绘制覆盖层
                            done += 1
                            self.progress.emit(done, total)

            # 5.4 写入缓存
            if config.get('enable_cache', True) and _HAS_CACHE and cache_writes_text:
                try:
                    _cache_put_batch(cache_writes_text, cache_writes_trans,
                                     self.src_lang, self.dest_lang,
                                     purpose=cache_purpose,
                                     provider=self.provider)
                except Exception as e:
                    # 写缓存失败只影响下次命中率，不该让本次译文丢掉
                    print(f'[cache] 写入失败，已忽略: {e}')

            # 5.5 AI 复核风险（仅创意工坊，且只在规则面板已出结果时）
            if (risk_enabled and self.provider == 'ai' and rule_report is not None
                    and ocr_texts and config.get('risk_ai', True)):
                ai_cfg = config.get('ai', {})
                if ai_cfg.get('api_key'):
                    try:
                        from shiyi.risk import assess_risk_ai, merge_reports
                        ai_report = assess_risk_ai(
                            ocr_texts,
                            api_key=ai_cfg.get('api_key', ''),
                            base_url=ai_cfg.get('base_url', ''),
                            model=ai_cfg.get('model', ''),
                        )
                        if ai_report is not None:
                            self.risk_ready.emit(merge_reports(rule_report, ai_report))
                    except Exception as e:
                        print(f'[risk] AI 复核失败: {e}')

            if self._abort:
                return

            elapsed = time.time() - start_time
            _finish(f'完成 ({elapsed:.1f}s)')

        except Exception as e:
            import traceback
            traceback.print_exc()
            if not self._abort:
                self.finished_error.emit(str(e)[:200])

    def abort(self):
        self._abort = True
