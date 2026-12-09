"""翻译核心：多翻译源（含 AI 翻译）、缓存、长句拆分、HTTP 连接复用"""

import re
import random
import time
import hashlib
import requests
from requests.adapters import HTTPAdapter
from concurrent.futures import ThreadPoolExecutor

from shiyi.config import config, game_dict, active_purpose
from shiyi.api_stats import record as _record_api_call, record_tokens as _record_tokens
from shiyi.mode_profile import (
    build_system_prompt,
    get_profile,
    normalize_purpose,
)

# ============================================================
# HTTP Session 复用（连接池，避免每条都重新握手）
# ============================================================

_session = requests.Session()
_adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
_session.mount('http://', _adapter)
_session.mount('https://', _adapter)

# ============================================================
# 语言代码映射
# ============================================================

LANG_MAP = {
    'en': 'en', 'ja': 'ja', 'ko': 'ko', 'zh-CN': 'zh',
    'fr': 'fr', 'de': 'de', 'es': 'es',
}
BAIDU_LANG_MAP = {
    'en': 'en', 'ja': 'jp', 'ko': 'kor', 'zh-CN': 'zh',
    'fr': 'fra', 'de': 'de', 'es': 'spa',
}
DEEPL_LANG_MAP = {
    'en': 'EN', 'ja': 'JA', 'ko': 'KO', 'zh-CN': 'ZH',
    'fr': 'FR', 'de': 'DE', 'es': 'ES',
}


# ============================================================
# 术语表：把固定译名（mod 名 / 游戏名 / 专有名词）替换为占位符，
# 翻译完成后再还原，避免模型乱译或前后不一致。
# ============================================================

def _is_ascii_word_char(ch):
    """ASCII 字母/数字才算单词字符（中文等不算，便于中文术语两边命中）。"""
    return ('0' <= ch <= '9') or ('a' <= ch <= 'z') or ('A' <= ch <= 'Z')


def _glossary_pre(text, glossary=None):
    """把术语替换为 [[G0]] 形式的占位符，返回 (text, mapping)。

    只按完整单词匹配：术语首尾若为 ASCII 字母/数字，则要求其前后不是
    ASCII 字母/数字。避免 BETA 里的 T、BlueStacks 里的 Stack 被误替换。
    """
    glossary = glossary if glossary is not None else game_dict
    if not glossary or not text:
        return text, []

    # 长词优先：保证 "CT Side" 先于 "CT" / "T" / "Side" 命中
    items = sorted(((src, dst) for src, dst in glossary.items() if src),
                   key=lambda kv: len(kv[0]), reverse=True)
    if not items:
        return text, []

    token_by_src = {}
    candidates = []
    for idx, (src, dst) in enumerate(items):
        token = f'[[G{idx}]]'
        token_by_src[src] = token
        candidates.append((token, dst))

    # 一次性替换：避免先替换出的 [[G0]] 被后面的短术语再次命中。
    # 边界只加在 ASCII 字母数字端，中文/标点旁仍可正常命中。
    def _part(src):
        head = r'(?<![0-9A-Za-z])' if _is_ascii_word_char(src[0]) else ''
        tail = r'(?![0-9A-Za-z])' if _is_ascii_word_char(src[-1]) else ''
        return head + re.escape(src) + tail

    pattern = re.compile('|'.join(_part(src) for src, _ in items))
    hit = set()

    def _repl(m):
        token = token_by_src[m.group(0)]
        hit.add(token)
        return token

    text = pattern.sub(_repl, text)
    # 只回传实际命中的映射，post 阶段少做无用替换
    return text, [(token, dst) for token, dst in candidates if token in hit]


def _glossary_post(text, mapping):
    """把占位符还原为译名"""
    for token, dst in mapping:
        text = text.replace(token, dst)
    return text


# ============================================================
# 翻译源
# ============================================================


def translate_baidu(text, src='en', dest='zh-CN', appid='', secret=''):
    """百度翻译"""
    if not appid or not secret:
        return None
    salt = str(random.randint(32768, 65536))
    sign_str = appid + text + salt + secret
    sign = hashlib.md5(sign_str.encode('utf-8')).hexdigest()
    url = 'https://fanyi-api.baidu.com/api/trans/vip/translate'
    params = {
        'q': text,
        'from': BAIDU_LANG_MAP.get(src, 'en'),
        'to': BAIDU_LANG_MAP.get(dest, 'zh'),
        'appid': appid,
        'salt': salt,
        'sign': sign,
    }
    try:
        _record_api_call()
        resp = _session.get(url, params=params, timeout=15)
        result = resp.json()
        if result.get('error_code') == '0':
            return ''.join(item.get('dst', '') for item in result.get('trans_result', []))
    except Exception as e:
        print(f'[translate_baidu] 失败: {e}')
    return None


def translate_deepl(text, src='en', dest='zh-CN', api_key=''):
    """DeepL 翻译"""
    if not api_key:
        return None
    url = 'https://api-free.deepl.com/v2/translate'
    params = {
        'text': text,
        'source_lang': DEEPL_LANG_MAP.get(src, 'EN'),
        'target_lang': DEEPL_LANG_MAP.get(dest, 'ZH'),
        'auth_key': api_key,
    }
    try:
        _record_api_call()
        resp = _session.post(url, data=params, timeout=15)
        result = resp.json()
        if 'translations' in result:
            return result['translations'][0]['text']
    except Exception as e:
        print(f'[translate_deepl] 失败: {e}')
    return None


# MyMemory 单次请求上限 500 字节（不是字符），且不认 auto 源语言。
# 这两个坑不处理的话，接口会把报错文本当成译文回显到屏幕上。

_MYMEMORY_MAX_BYTES = 480
_MYMEMORY_ERROR_MARKERS = (
    'INVALID SOURCE LANGUAGE',
    'INVALID LANGUAGE PAIR',
    'QUERY LENGTH LIMIT EXCEEDED',
    'PLEASE SELECT TWO DISTINCT LANGUAGES',
    'MYMEMORY WARNING',
    'TOO MANY REQUESTS',
)
_mymemory_blocked_until = 0.0


def _detect_lang(text):
    """粗略判断源语言：真实语言代码，供不支持 auto 的接口使用"""
    if re.search(r'[\u3040-\u30FF]', text):
        return 'ja'
    if re.search(r'[\uAC00-\uD7AF]', text):
        return 'ko'
    if re.search(r'[\u4E00-\u9FFF]', text):
        return 'zh-CN'
    return 'en'


def _chunk_for_mymemory(text, limit=_MYMEMORY_MAX_BYTES):
    """按字节上限切分，优先在句末标点/空格处断开"""
    if len(text.encode('utf-8')) <= limit:
        return [text]
    chunks = []
    rest = text
    while rest:
        if len(rest.encode('utf-8')) <= limit:
            chunks.append(rest)
            break
        # 二分找出不超过 limit 字节的最长前缀
        lo, hi = 0, len(rest)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(rest[:mid].encode('utf-8')) <= limit:
                lo = mid
            else:
                hi = mid - 1
        cut = max(lo, 1)
        window = rest[:cut]
        # 优先句末/逗号，其次空格，都没有就硬切
        idx = max((window.rfind(p) for p in '.!?。！？；;，,、'), default=-1)
        if idx >= cut // 2:
            cut = idx + 1
        else:
            sp = window.rfind(' ')
            if sp >= cut // 2:
                cut = sp + 1
        chunks.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [c for c in chunks if c]


def translate_mymemory(text, src='en', dest='zh-CN', email=''):
    """MyMemory 免费翻译（自动处理 auto 源语言与 500 字节上限）"""
    global _mymemory_blocked_until
    import time as _t

    if not text or not text.strip():
        return text
    if _mymemory_blocked_until > _t.time():
        return None

    if src in (None, '', 'auto'):
        src = _detect_lang(text)
    src_code = LANG_MAP.get(src, src)
    dest_code = LANG_MAP.get(dest, dest)
    if src_code == dest_code:
        return text
    if not email:
        email = (config.get('mymemory') or {}).get('email', '')

    url = 'https://api.mymemory.translated.net/get'
    chunks = _chunk_for_mymemory(text)
    results = []
    ok = 0
    for chunk in chunks:
        params = {'q': chunk, 'langpair': f'{src_code}|{dest_code}'}
        if email:
            params['de'] = email
        try:
            _record_api_call()
            resp = _session.get(url, params=params, timeout=10)
            if resp.status_code == 429:
                _mymemory_blocked_until = _t.time() + 60
                results.append(chunk)
                continue
            result = resp.json()
            data = result.get('responseData') or {}
            translated = data.get('translatedText')
            status = result.get('responseStatus')
            if not translated or (status not in (200, '200', None)):
                results.append(chunk)
                continue
            upper = translated.upper()
            if any(m in upper for m in _MYMEMORY_ERROR_MARKERS):
                # 配额用完时别再继续打接口
                if 'MYMEMORY WARNING' in upper or 'TOO MANY REQUESTS' in upper:
                    _mymemory_blocked_until = _t.time() + 300
                results.append(chunk)
                continue
            import html as _html
            results.append(_html.unescape(translated.strip()))
            ok += 1
        except Exception as e:
            print(f'[translate_mymemory] 失败: {e}')
            results.append(chunk)

    if ok == 0:
        return None
    return ' '.join(r for r in results if r)


def translate_youdao(text, src='en', dest='zh-CN', appid='', secret=''):
    """有道翻译（需注册）

    免费额度：48 万字符/月，国内速度快、稳定
    文档：https://ai.youdao.com/DOCSIRMA/html/trans/api/wbfy/index.html
    """
    if not appid or not secret:
        return None
    import time as _t
    import uuid as _uuid

    youdao_lang_map = {
        'en': 'en', 'ja': 'ja', 'ko': 'ko', 'zh-CN': 'zh-CHS',
        'fr': 'fr', 'de': 'de', 'es': 'es',
    }
    from_lang = youdao_lang_map.get(src, 'en')
    to_lang = youdao_lang_map.get(dest, 'zh-CHS')

    salt = _uuid.uuid4().hex
    curtime = str(int(_t.time()))
    # sign = sha1(appid + input + salt + curtime + secret)
    sign_str = appid + text + salt + curtime + secret
    import hashlib as _h
    sign = _h.sha1(sign_str.encode('utf-8')).hexdigest()

    url = 'https://openapi.youdao.com/api'
    params = {
        'q': text,
        'from': from_lang,
        'to': to_lang,
        'appKey': appid,
        'salt': salt,
        'sign': sign,
        'signType': 'v1',
        'curtime': curtime,
    }
    try:
        _record_api_call()
        resp = _session.post(url, data=params, timeout=15)
        result = resp.json()
        if result.get('errorCode') == '0':
            return ''.join(result.get('translation', []))
        else:
            print(f'[translate_youdao] 错误码: {result.get("errorCode")}')
    except Exception as e:
        print(f'[translate_youdao] 失败: {e}')
    return None


def translate_google_free(text, src='en', dest='zh-CN'):
    """Google 免费翻译"""
    src_code = LANG_MAP.get(src, src)
    dest_code = LANG_MAP.get(dest, dest)
    url = 'https://translate.googleapis.com/translate_a/single'
    params = {
        'client': 'gtx',
        'sl': src_code,
        'tl': dest_code,
        'dt': 't',
        'q': text,
    }
    try:
        _record_api_call()
        resp = _session.get(url, params=params, timeout=10,
                            headers={'User-Agent': 'Mozilla/5.0'})
        result = resp.json()
        if result and result[0]:
            return ''.join(seg[0] for seg in result[0] if seg[0])
    except Exception as e:
        print(f'[translate_google_free] 失败: {e}')
    return None


def translate_ai(text, src='en', dest='zh-CN', api_key='', base_url='', model='',
                 purpose=None):
    """AI 翻译（OpenAI 兼容接口）

    支持任意 OpenAI 兼容的 API：
      - 官方 OpenAI: https://api.openai.com/v1
      - 豆包/火山引擎: https://ark.cn-beijing.volces.com/api/v3
      - DeepSeek: https://api.deepseek.com/v1
      - 其他中转站

    purpose: 'vn' | 'page' | 'workshop'，决定 system prompt 与温度；
             不传时读取当前配置的翻译用途。
    """
    if not model:
        return None

    if not base_url:
        base_url = 'https://api.openai.com/v1'

    base_url = base_url.rstrip('/')
    if not base_url.endswith('/chat/completions'):
        base_url = base_url + '/chat/completions'

    lang_name = {
        'en': 'English', 'ja': 'Japanese', 'ko': 'Korean',
        'zh-CN': 'Simplified Chinese', 'fr': 'French',
        'de': 'German', 'es': 'Spanish',
    }
    src_name = 'the source language' if src == 'auto' else lang_name.get(src, src)
    dest_name = lang_name.get(dest, dest)

    purpose = normalize_purpose(purpose if purpose is not None else active_purpose())
    profile = get_profile(purpose)
    system_prompt = build_system_prompt(purpose, src_name, dest_name)
    protected_text, gmap = _glossary_pre(text)
    prompt = (
        f'Translate the following text from {src_name} to {dest_name}. '
        f'Follow the mode-specific rules in the system message. '
        f'Only output the translation, no explanations, no quotes. '
        f'Keep placeholders like [[G0]] unchanged.\n\n'
        f'{protected_text}'
    )

    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    payload = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': prompt},
        ],
        'temperature': profile['temperature'],
        'max_tokens': profile['max_tokens'],
    }

    try:
        _record_api_call()
        resp = _session.post(base_url, json=payload, headers=headers, timeout=15)
        result = resp.json()
        _record_tokens(result.get('usage', {}).get('total_tokens', 0))
        if 'choices' in result and result['choices']:
            return _glossary_post(result['choices'][0]['message']['content'].strip(), gmap)
        elif 'error' in result:
            print(f'[translate_ai] API错误: {result["error"]}')
    except Exception as e:
        print(f'[translate_ai] 失败: {e}')
    return None


def translate_ai_batch(texts, src='en', dest='zh-CN', api_key='', base_url='', model='',
                       purpose=None):
    """AI 批量翻译：一次请求翻译多条文本，大幅减少网络往返

    返回与 texts 等长的列表；翻译失败的条目回退为原文。
    purpose 与 translate_ai 一致，决定整批文本使用的 system prompt。
    """
    if not texts:
        return []
    if not model:
        return None

    if not base_url:
        base_url = 'https://api.openai.com/v1'
    base_url = base_url.rstrip('/')
    if not base_url.endswith('/chat/completions'):
        base_url = base_url + '/chat/completions'

    lang_name = {
        'en': 'English', 'ja': 'Japanese', 'ko': 'Korean',
        'zh-CN': 'Simplified Chinese', 'fr': 'French',
        'de': 'German', 'es': 'Spanish',
    }
    src_name = 'the source language' if src == 'auto' else lang_name.get(src, src)
    dest_name = lang_name.get(dest, dest)

    purpose = normalize_purpose(purpose if purpose is not None else active_purpose())
    profile = get_profile(purpose)
    system_prompt = build_system_prompt(purpose, src_name, dest_name, batch=True)

    # 分批处理，每批最多 30 条或 4000 字符，避免超出 token 限制
    batches = []
    cur_batch = []
    cur_chars = 0
    max_batch_chars = 3500
    for i, t in enumerate(texts):
        if cur_chars + len(t) > max_batch_chars and cur_batch:
            batches.append(cur_batch)
            cur_batch = []
            cur_chars = 0
        cur_batch.append((i, t))
        cur_chars += len(t) + 10  # 每条约 10 字符的编号开销
    if cur_batch:
        batches.append(cur_batch)

    result = list(texts)  # 默认返回原文
    any_success = False
    for batch in batches:
        gmaps = []
        protected_texts = []
        for _, t in batch:
            p, gm = _glossary_pre(t)
            protected_texts.append(p)
            gmaps.append(gm)
        numbered = '\n'.join(f'{i+1}. {t}' for i, t in enumerate(protected_texts))
        prompt = (
            f'Translate each line below from {src_name} to {dest_name}. '
            f'Keep the line numbers and placeholders like [[G0]] unchanged. '
            f'Output ONLY the translated lines in the same numbered format.\n\n'
            f'{numbered}'
        )

        headers = {'Content-Type': 'application/json'}
        if api_key:
            headers['Authorization'] = f'Bearer {api_key}'
        payload = {
            'model': model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': prompt},
            ],
            'temperature': profile['temperature'],
            'max_tokens': max(4000, profile['max_tokens']),
        }

        try:
            _record_api_call()
            resp = _session.post(base_url, json=payload, headers=headers, timeout=30)
            resp.raise_for_status()
            result_data = resp.json()
            _record_tokens(result_data.get('usage', {}).get('total_tokens', 0))
            if 'choices' in result_data and result_data['choices']:
                content = result_data['choices'][0]['message']['content'].strip()
                # 解析返回内容，尝试多种格式
                translated = _parse_batch_response(content, len(protected_texts))
                batch_ok = False
                for j, (orig_idx, _) in enumerate(batch):
                    if j < len(translated) and translated[j]:
                        result[orig_idx] = _glossary_post(translated[j], gmaps[j])
                        batch_ok = True
                any_success = any_success or batch_ok
        except Exception as e:
            print(f'[translate_ai_batch] 批次失败: {e}')
            # 保留原文作为回退

    # 所有批次都失败时返回 None，让调用方回退到免费翻译源
    return result if any_success else None


def _parse_batch_response(content, expected_count):
    """解析 AI 批量翻译返回内容，支持多种格式。

    必须按「行号」映射到对应原文，不能按出现顺序：
    模型可能加一句开场白（"以下是翻译："）、跳号或调换顺序，
    按顺序追加会让整批译文错位一行 —— 第 1 条原文显示开场白，
    最后一条原文干脆没有译文。
    """
    lines = content.split('\n')
    by_number = {}      # 行号 → 译文
    unnumbered = []     # 没有行号的纯文本行

    for line in lines:
        line = line.strip()
        if not line:
            continue
        # 代码围栏 / 明显的说明性抬头直接跳过
        if line.startswith('```') or line.startswith(('Translation:', '翻译结果', '译文')):
            continue
        m = re.match(r'^(\d+)\s*[.)\]:、]\s*(.*)$', line)
        if m:
            num = int(m.group(1))
            if 1 <= num <= expected_count:
                by_number[num] = m.group(2).strip()
        elif not re.match(r'^\s*(?:[-*>#]|=\s*\d)', line):
            unnumbered.append(line)

    # 有行号就按行号映射；缺失的行号再由无编号行按顺序补位
    translated = []
    leftover = list(unnumbered)
    for i in range(1, expected_count + 1):
        if i in by_number:
            translated.append(by_number[i])
        elif leftover:
            translated.append(leftover.pop(0))
        else:
            translated.append('')

    # 一条行号都没解析出来时，退回「整段按行切分」
    if not by_number and len(unnumbered) >= expected_count:
        translated = unnumbered[:expected_count]

    return translated[:expected_count]


PROVIDERS = {
    'ai': {
        'name': 'AI 翻译', 'func': translate_ai, 'needs_key': True,
        'desc': '翻译质量最佳，支持上下文理解。需配置 API Key / 模型 / 地址',
    },
    'baidu': {
        'name': '百度翻译', 'func': translate_baidu, 'needs_key': True,
        'desc': '国内速度快，需注册 AppID/密钥，免费额度 1万字符/月',
    },
    'youdao': {
        'name': '有道翻译', 'func': translate_youdao, 'needs_key': True,
        'desc': '国内稳定，免费额度 48万字符/月，需注册 AppID/密钥',
    },
    'deepl': {
        'name': 'DeepL', 'func': translate_deepl, 'needs_key': True,
        'desc': '翻译质量最高，适合长文/文学，需注册 API Key，免费 50万字符/月',
    },
    'mymemory': {
        'name': 'MyMemory 免费', 'func': translate_mymemory, 'needs_key': False,
        'desc': '无需配置即用，速度一般，适合快速体验（每日有额度限制）',
    },
    'google_free': {
        'name': 'Google 免费（需代理）', 'func': translate_google_free, 'needs_key': False,
        'desc': '翻译质量好，但国内不可用，需自备代理。仅在能访问 Google 时选择',
    },
}


# ============================================================
# 翻译核心
# ============================================================

# 单句翻译的内存缓存：key -> (译文, 写入时间戳)。时间戳用于按用途/年龄清理，
# 页面翻译与创意工坊的短命缓存依赖它（见 shiyi/cache_policy.py）。
_translate_cache = {}
translate_pool = ThreadPoolExecutor(max_workers=8)
_MAX_CACHE_SIZE = 2000


def purge_translate_cache(purposes=None, older_than=None, now=None):
    """清理单句翻译的内存缓存。

    purposes: 只清这些用途的键（键前缀为 'page|' / 'workshop|'），None 表示全部；
    older_than: 只清写入时间早于 now - older_than 的条目（秒），None 表示不限。
    返回删除条数。
    """
    now = time.time() if now is None else now
    scopes = tuple(f'{p}|' for p in purposes) if purposes else ()
    doomed = []
    for key, value in list(_translate_cache.items()):
        if scopes and not key.startswith(scopes):
            continue
        if older_than is not None:
            ts = value[1] if isinstance(value, tuple) else 0.0
            if ts >= now - max(0, float(older_than)):
                continue
        doomed.append(key)
    for key in doomed:
        _translate_cache.pop(key, None)
    return len(doomed)


def is_target_language(text, lang):
    patterns = {
        'en': [r'[a-zA-Z]'],
        'ja': [r'[\u3040-\u309F\u30A0-\u30FF]'],
        'ko': [r'[\uAC00-\uD7AF\u1100-\u11FF]'],
        'zh-CN': [r'[\u4E00-\u9FFF]'],
        'fr': [r'[a-zA-Z]'],
        'de': [r'[a-zA-Z]'],
        'es': [r'[a-zA-Z]'],
    }.get(lang, [])
    if not patterns:
        return True
    return bool(re.search('|'.join(patterns), text))


def _normalize_text(text):
    """归一化文本：去除多余空白、统一标点，让缓存更鲁棒"""
    if not text:
        return ''
    t = text.strip()
    t = re.sub(r'\s+', ' ', t)
    t = t.replace(' ", "', '", "')
    return t


def _cache_key(text, src, dest, purpose='', provider=''):
    """缓存键：AI 翻译要带上用途，避免页面/视觉小说/创意工坊复用错译文。

    provider 也要进键：不同引擎对同一句话的译文不同（DeepL 和百度
    措辞不一样），切换引擎后必须重新翻，不能命中上一个引擎的旧译文。
    """
    scope = f'{purpose}|' if purpose else ''
    eng = f'{provider}|' if provider else ''
    return f"{scope}{eng}{src}|{dest}|{_normalize_text(text)}"


def split_sentences(text, max_len=480):
    """长文本按句末标点拆分，支持中英文混排

    先按标点拆分，单句过长则：
    - 英文：按空格拆词
    - 中文：按字符数硬切（在标点处优先切）
    """
    if not text or len(text) <= max_len:
        return [text] if text else []

    parts = re.split(r'(?<=[.!?。！？；;])\s+', text)
    parts = [p for p in parts if p.strip()]
    result = []
    for p in parts:
        if len(p) <= max_len:
            result.append(p)
        else:
            # 尝试按空格拆词（适用于英文）
            if ' ' in p:
                words = p.split()
                cur = ''
                for w in words:
                    if len(cur) + len(w) + 1 <= max_len:
                        cur = (cur + ' ' + w).strip()
                    else:
                        if cur:
                            result.append(cur)
                        cur = w
                if cur:
                    result.append(cur)
            else:
                # 中文/日文：按字符硬切，尽量在标点处断开
                i = 0
                while i < len(p):
                    end = min(i + max_len, len(p))
                    # 尝试在标点处断开，避免截断句子
                    if end < len(p):
                        for j in range(end, max(i + max_len // 2, i + 1), -1):
                            if j < len(p) and p[j - 1] in '。！？；.!?;':
                                end = j
                                break
                    result.append(p[i:end])
                    i = end
    return [r for r in result if r]


def translate_one(text, src='en', dest='zh-CN', provider=None):
    """翻译单条文本，带缓存和长句拆分"""
    if not text or not text.strip():
        return text

    provider_key = provider or config.get('translation_source', 'mymemory')
    purpose = active_purpose() if provider_key == 'ai' else ''
    key = _cache_key(text, src, dest, purpose, provider=provider_key)
    if key in _translate_cache:
        return _translate_cache[key][0]

    sentences = split_sentences(text, max_len=480)
    if not sentences:
        return text

    # AI 翻译源：整段由 worker 批量处理，此处仅单句调用
    if provider_key == 'ai':
        ai_cfg = config.get('ai', {})
        api_key = ai_cfg.get('api_key', '')
        base_url = ai_cfg.get('base_url', '')
        model = ai_cfg.get('model', '')
        if model and (api_key or 'deepseek' not in (base_url or '').lower()):
            translated_parts = []
            for s in sentences:
                r = translate_ai(s, src, dest, api_key=api_key, base_url=base_url,
                                 model=model, purpose=purpose)
                # AI 失败回退到 mymemory（而非 google_free，国内不可用）
                if not r:
                    r = translate_mymemory(s, src, dest) or s
                translated_parts.append(r)
        else:
            # 未配置 AI key，直接走 mymemory 兜底
            translated_parts = [_translate_single_sentence(s, src, dest, 'mymemory') for s in sentences]

    elif provider_key in ('baidu', 'youdao', 'deepl'):
        # 有密钥的翻译源：逐句翻译，失败自动回退（_translate_single_sentence 内置回退链）
        translated_parts = [_translate_single_sentence(s, src, dest, provider_key) for s in sentences]

    else:
        # 无密钥翻译源（mymemory / google_free）：并行翻译各句子
        # 限制并发数避免被免费API限流
        from concurrent.futures import ThreadPoolExecutor as _TPE
        _sent_pool = _TPE(max_workers=min(2, len(sentences)))
        try:
            futures = {}
            for s in sentences:
                fut = _sent_pool.submit(_translate_single_sentence, s, src, dest, provider_key)
                futures[fut] = s

            translated_parts = []
            # 按原顺序收集结果
            _order_map = {}
            for fut in futures:
                idx = list(futures.keys()).index(fut)
                try:
                    result = fut.result(timeout=15)
                except Exception:
                    result = futures[fut]
                _order_map[idx] = result

            for i in range(len(sentences)):
                translated_parts.append(_order_map.get(i, sentences[i]))
        finally:
            _sent_pool.shutdown(wait=False)

    final = ' '.join(translated_parts) if len(translated_parts) > 1 else translated_parts[0]

    if len(_translate_cache) > _MAX_CACHE_SIZE:
        # 淘汰最旧的一半
        keys = list(_translate_cache.keys())
        for k in keys[:len(keys) // 2]:
            del _translate_cache[k]
    _translate_cache[key] = (final, time.time())
    return final


def _translate_single_sentence(sentence, src, dest, provider_key):
    """翻译单个句子，带回退逻辑

    回退链：用户选择源 → mymemory（免费兜底）→ 原文
    绝不回退到 google_free（国内不可用）
    """
    prov = PROVIDERS.get(provider_key, PROVIDERS['mymemory'])
    func = prov['func']

    # 有密钥的源：传入凭据
    if provider_key == 'baidu':
        appid = config.get('baidu', {}).get('appid', '')
        secret = config.get('baidu', {}).get('secret', '')
        if appid and secret:
            r = func(sentence, src, dest, appid=appid, secret=secret)
        else:
            r = None
    elif provider_key == 'youdao':
        youdao_cfg = config.get('youdao', {})
        appid = youdao_cfg.get('appid', '')
        secret = youdao_cfg.get('secret', '')
        if appid and secret:
            r = func(sentence, src, dest, appid=appid, secret=secret)
        else:
            r = None
    elif provider_key == 'deepl':
        api_key = config.get('deepl', {}).get('api_key', '')
        if api_key:
            r = func(sentence, src, dest, api_key=api_key)
        else:
            r = None
    else:
        r = func(sentence, src, dest)

    # 回退链：用户源失败 → mymemory（免费兜底，国内可用）→ 原文
    if not r and provider_key != 'mymemory':
        r = translate_mymemory(sentence, src, dest)
    if not r:
        r = sentence
    return r
