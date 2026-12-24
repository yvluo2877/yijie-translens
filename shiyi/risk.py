"""Steam 创意工坊病毒 MOD 风险评估

三条已知特征（来自用户经验，写入规则和 AI 提示词）：
1. 评论数为 0：黄色预警，谨慎下载，默认按可疑处理。
2. 评论区被关闭，但发布者看起来是正常玩家：
   账号很可能已被病毒 MOD 盗用/劫持，不要下载。
3. 短时间内出现大量好评，评论时间高度集中，
   甚至评论数 ≈ 订阅数（1:1）：疑似刷数据。

网页/客户端里的评论数、订阅数、评论时间都从 OCR 文本里解析；
有 AI Key 时再让 DeepSeek 基于同一份文本复核一次（提示词见 RISK_SYSTEM_PROMPT）。
"""

import re
import json
import time
import hashlib
from dataclasses import dataclass, field

from shiyi.api_stats import record as _record_api_call, record_tokens as _record_tokens

# ============================================================
# 数据结构
# ============================================================

LEVEL_SAFE = 'safe'
LEVEL_CAUTION = 'caution'
LEVEL_DANGER = 'danger'
LEVEL_UNKNOWN = 'unknown'

LEVEL_NAMES = {
    LEVEL_SAFE: '安全',
    LEVEL_CAUTION: '谨慎',
    LEVEL_DANGER: '高危',
    LEVEL_UNKNOWN: '待分析',
}


@dataclass
class RiskReport:
    score: int = 0
    level: str = LEVEL_UNKNOWN
    subs: int = None
    comments: int = None
    ratio: float = None
    favorites: int = None
    ratio_base: str = ''  # '订阅' / '收藏'
    comments_closed: bool = False
    recent_comments: int = 0
    visible_comments: int = 0
    praise_count: int = 0
    reasons: list = field(default_factory=list)
    source: str = 'rule'  # rule / ai / rule+ai

    @property
    def level_name(self):
        return LEVEL_NAMES.get(self.level, '待分析')


# ============================================================
# 文本解析
# ============================================================

_FULLWIDTH = str.maketrans('０１２３４５６７８９，．：', '0123456789,.:')


def _clean_int(raw):
    if not raw:
        return None
    s = raw.translate(_FULLWIDTH)
    digits = re.sub(r'[^0-9]', '', s)
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


_NUM = r'([0-9０-９][0-9０-９,，.．\s]*)'

_COMMENT_PATTERNS = [
    re.compile(_NUM + r'\s*条\s*评论', re.I),
    re.compile(r'评论\s*(?:数|总数)?\s*[:：]?\s*' + _NUM, re.I),
    re.compile(_NUM + r'\s+comments?\b', re.I),
    re.compile(r'comments?\s*[:：]?\s*' + _NUM, re.I),
    re.compile(_NUM + r'\s*条?\s*留言', re.I),
    re.compile(r'留言\s*(?:数)?\s*[:：]?\s*' + _NUM, re.I),
]

_SUB_PATTERNS = [
    re.compile(_NUM + r'\s*(?:人)?\s*(?:已)?订阅', re.I),
    re.compile(r'订阅\s*(?:数|人数|者)?\s*[:：]?\s*' + _NUM, re.I),
    re.compile(_NUM + r'\s+subscribers?\b', re.I),
    re.compile(r'subscribers?\s*[:：]?\s*' + _NUM, re.I),
]

# 物品页通常不公开订阅数，但会显示“收藏”数，作为活跃度/可信度的替代指标
_FAV_PATTERNS = [
    re.compile(_NUM + r'\s*(?:人)?\s*(?:已)?收藏', re.I),
    re.compile(r'收藏\s*(?:数|人数)?\s*[:：]?\s*' + _NUM, re.I),
    re.compile(_NUM + r'\s+favorites?\b', re.I),
    re.compile(r'favorites?\s*[:：]?\s*' + _NUM, re.I),
]

_CLOSED_PATTERNS = [
    re.compile(r'(?:评论(?:功能|区)?|发表评论|回复)\s*(?:已|被)?\s*(?:关闭|禁用|停用)'),
    re.compile(r'(?:关闭|禁用|停用)了?\s*(?:评论|评论功能|评论回复)'),
    re.compile(r'(?:无法|不能)\s*(?:发表|提交|回复)?\s*评论'),
    re.compile(r'comments?\s+(?:are|have been|has been)\s+(?:closed|disabled|turned off)', re.I),
    re.compile(r'commenting\s+(?:is|has been)\s+(?:closed|disabled|turned off)', re.I),
    re.compile(r'(?:closed|disabled)\s+comments?', re.I),
]

_TIME_CN = re.compile(r'(\d+)\s*(秒|分钟|小时|天|周|个?月|年)\s*前')
_TIME_EN = re.compile(
    r'(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago', re.I)
_TIME_NOW = re.compile(r'刚刚|今天|昨天|today|yesterday|just now', re.I)

_PRAISE = (
    '好评', '太棒', '很棒', '支持', '感谢', '喜欢', '推荐', '神器', '牛',
    'great', 'good mod', 'love', 'amazing', 'excellent', 'recommend', 'nice',
)


def _find_count(texts, patterns):
    """在文本里找最大计数值（同一页面可能有 0 和按钮文字）"""
    best = None
    for text in texts:
        for pat in patterns:
            for m in pat.finditer(text):
                n = _clean_int(m.group(1))
                if n is None:
                    continue
                if best is None or n > best:
                    best = n
    return best


# OCR 常把「864」和「收藏」识别成两行，或把评论入口识别成「查看所有913,9」
_VIEW_ALL_RE = re.compile(
    r'查看所有\s*([0-9０-９][0-9０-９,，.．\s]*)\s*条?\s*(?:评论|comments?)\b',
    re.I,
)
_PURE_NUM_RE = re.compile(r'^[0-9０-９,，.．\s]+$')
_COUNT_ANCHOR_EXCLUDE = (
    '已订阅', '订阅即可', '订阅后', '取消订阅', '收藏此', '添加到合集', '分享',
)


def _find_count_near_keywords(texts, keywords, max_gap=2):
    """数字与标签被 OCR 拆成相邻文本行时，在关键词附近找独立数字。"""
    for i, text in enumerate(texts):
        if not any(k in text for k in keywords):
            continue
        if any(x in text for x in _COUNT_ANCHOR_EXCLUDE):
            continue
        for j in range(max(0, i - max_gap), min(len(texts), i + max_gap + 1)):
            if j == i:
                continue
            candidate = (texts[j] or '').strip()
            if not _PURE_NUM_RE.match(candidate):
                continue
            n = _clean_int(candidate)
            if n is not None:
                return n
    return None


def _is_recent_time(text):
    """这条文本里是否带“最近”的评论时间"""
    m = _TIME_CN.search(text)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        if unit in ('秒', '分钟', '小时', '刚刚'):
            return True
        if unit == '天':
            return n <= 7
        if unit == '周':
            return n <= 1
        return False
    m = _TIME_EN.search(text)
    if m:
        n = int(m.group(1))
        unit = m.group(2).lower()
        if unit in ('second', 'minute', 'hour'):
            return True
        if unit == 'day':
            return n <= 7
        if unit == 'week':
            return n <= 1
        return False
    return bool(_TIME_NOW.search(text))


def _has_time_marker(text):
    return bool(_TIME_CN.search(text) or _TIME_EN.search(text) or _TIME_NOW.search(text))


# ============================================================
# 规则评估
# ============================================================

def _level_for(score):
    if score >= 60:
        return LEVEL_DANGER
    if score >= 30:
        return LEVEL_CAUTION
    return LEVEL_SAFE


def analyze_texts(texts):
    """根据一屏 OCR 文本给出规则风险报告（无需网络）"""
    texts = [t.strip() for t in (texts or []) if t and t.strip()]
    report = RiskReport()

    if not texts:
        report.reasons.append('未识别到页面文字')
        return report

    subs = _find_count(texts, _SUB_PATTERNS)
    if subs is None:
        subs = _find_count_near_keywords(texts, ('订阅', 'subscribers'))

    favorites = _find_count(texts, _FAV_PATTERNS)
    if favorites is None:
        # 有些页面 OCR 会吞掉「收藏」标签，只留下数字 + 「奖励 / 分享」
        favorites = _find_count_near_keywords(texts, ('收藏', 'favorites', '奖励'))

    comments = _find_count(texts, _COMMENT_PATTERNS)
    if comments is None:
        # Steam 的「查看所有 N 条评论」入口常被 OCR 截成「查看所有913,9」
        for text in texts:
            m = _VIEW_ALL_RE.search(text)
            if m:
                comments = _clean_int(m.group(1))
                break
    if comments is None:
        comments = _find_count_near_keywords(texts, ('评论', 'comments'))

    closed = any(p.search(t) for t in texts for p in _CLOSED_PATTERNS)

    time_lines = [t for t in texts if _has_time_marker(t)]
    recent_lines = [t for t in time_lines if _is_recent_time(t)]
    praise_lines = [t for t in texts if any(k in t.lower() for k in _PRAISE)]

    report.subs = subs
    report.comments = comments
    report.favorites = favorites
    report.comments_closed = closed
    report.recent_comments = len(recent_lines)
    report.visible_comments = len(time_lines)
    report.praise_count = len(praise_lines)

    denom = subs if subs else favorites
    if denom and denom > 0 and comments is not None:
        report.ratio = round(comments / denom, 2)
        report.ratio_base = '订阅' if subs else '收藏'

    score = 0
    reasons = []

    # 特征 2：评论区关闭（最危险）
    if closed:
        score += 55
        reasons.append('评论区已关闭：正常 MOD 很少关评论，可能是被盗账号/病毒 MOD')

    # 特征 1：评论数为 0
    if comments == 0:
        score += 35
        reasons.append('评论数为 0：谨慎下载，默认按可疑处理')

    # 特征 3a：评论/订阅（或收藏）比例异常
    base = report.ratio_base or '订阅'
    if report.ratio is not None:
        if 0.8 <= report.ratio <= 1.25 and comments >= 5:
            score += 40
            score = max(score, 60)  # 评论数≈订阅数/收藏数，直接高危
            reasons.append(f'评论/{base} ≈ {report.ratio:.2f}（接近 1:1），疑似刷评')
        elif report.ratio >= 0.5 and comments >= 8:
            score += 25
            reasons.append(f'评论/{base} = {report.ratio:.2f}，评论偏多，留意刷评')

    # 特征 3b：短时间内评论集中
    if report.visible_comments >= 4:
        recent_ratio = report.recent_comments / report.visible_comments
        if report.recent_comments >= 10 and recent_ratio >= 0.7:
            score += 35
            score = max(score, 45)
            reasons.append(
                f'近 7 天评论 {report.recent_comments}/{report.visible_comments}，'
                f'集中投放明显，疑似刷好评')
        elif report.recent_comments >= 6 and recent_ratio >= 0.5:
            score += 25
            score = max(score, 35)
            reasons.append(
                f'近期评论占比 {recent_ratio:.0%}（{report.recent_comments} 条），'
                f'评论时间过于集中')
        elif report.recent_comments >= 6 and report.praise_count >= 6:
            score += 12
            reasons.append('短时间内出现较多好评，注意核对评论时间')

    # 没有任何可判断的数据
    if comments is None and subs is None and favorites is None and not closed:
        report.score = 0
        report.level = LEVEL_UNKNOWN
        report.reasons = ['未识别到评论数/订阅数（建议打开 MOD 详情页并滚到评论区）']
        return report

    score = min(100, score)
    # 评论区关闭直接拉到高危，避免其他项太少导致看起来“安全”
    if closed:
        score = max(score, 65)
    # 评论为 0 至少是黄色预警
    if comments == 0:
        score = max(score, 35)

    report.score = score
    report.level = _level_for(score)
    if not reasons:
        reasons.append('未发现已知风险特征，仍建议查看评论时间与发布者信息')
    report.reasons = reasons
    return report


# ============================================================
# AI 复核（DeepSeek / 任意 OpenAI 兼容接口）
# ============================================================

RISK_SYSTEM_PROMPT = """你是 Steam 创意工坊的安全审核助手。根据页面的 OCR 文本，
判断当前 MOD 是否为“病毒 / 盗号 / 刷评”高风险。已知三类特征：

1. 评论数为 0：黄色预警，谨慎下载，默认按可疑处理。
2. 评论区被关闭，但发布者看起来是正常玩家：账号可能已被病毒 MOD 劫持盗用，
   不要下载，这个账号已经不是原来的主人。
3. 短时间内出现大量好评，评论时间高度集中，甚至评论数 ≈ 订阅数（1:1）：
   典型的刷数据/刷好评，疑似钓鱼或病毒 MOD。

请结合评论数、订阅数、评论时间分布、评论内容是否空洞重复、发布者信息等，
给出 0-100 的风险分。只输出 JSON，不要输出其他文字：
{"score": 0, "level": "safe|caution|danger", "reasons": ["不超过3条简短中文理由"]}

评分参考：<30 = safe，30-59 = caution，>=60 = danger。
评论数为 0 至少给 35 分；评论区关闭至少给 65 分；评论/订阅 >= 1 给 60 分以上。"""

_ai_cache = {}
_AI_CACHE_TTL = 600


def _ai_cache_key(texts, model):
    raw = ('\n'.join(sorted(texts)) + '|' + (model or '')).encode('utf-8', 'ignore')
    return hashlib.md5(raw).hexdigest()


def assess_risk_ai(texts, api_key='', base_url='', model=''):
    """调用 AI 复核风险；失败返回 None。结果带缓存，避免每帧都请求"""
    texts = [t.strip() for t in (texts or []) if t and t.strip()]
    if not texts or not model:
        return None
    if not api_key and 'deepseek' in (base_url or '').lower():
        return None

    key = _ai_cache_key(texts, model)
    cached = _ai_cache.get(key)
    if cached and time.time() - cached[1] < _AI_CACHE_TTL:
        return cached[0]

    context = '\n'.join(texts)
    if len(context) > 3500:
        context = context[:3500] + '\n…'
    if len(context.strip()) < 20:
        return None

    if not base_url:
        base_url = 'https://api.openai.com/v1'
    url = base_url.rstrip('/')
    if not url.endswith('/chat/completions'):
        url += '/chat/completions'

    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    payload = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': RISK_SYSTEM_PROMPT},
            {'role': 'user', 'content': '以下是 Steam 创意工坊页面的 OCR 文本：\n\n' + context},
        ],
        'temperature': 0,
        'max_tokens': 400,
    }

    try:
        import requests
        _record_api_call()
        resp = requests.post(url, json=payload, headers=headers, timeout=20)
        data = resp.json()
        _record_tokens(data.get('usage', {}).get('total_tokens', 0))
        content = data['choices'][0]['message']['content'].strip()
        start, end = content.find('{'), content.rfind('}')
        if start < 0 or end <= start:
            return None
        obj = json.loads(content[start:end + 1])
        score = max(0, min(100, int(float(obj.get('score', 0)))))
        level = obj.get('level')
        if level not in (LEVEL_SAFE, LEVEL_CAUTION, LEVEL_DANGER):
            level = _level_for(score)
        reasons = [str(r).strip() for r in (obj.get('reasons') or []) if str(r).strip()][:3]
        report = RiskReport(
            score=score, level=level, reasons=reasons, source='ai')
        _ai_cache[key] = (report, time.time())
        return report
    except Exception as e:
        print(f'[risk_ai] 失败: {e}')
        return None


def merge_reports(rule, ai):
    """规则报告 + AI 报告合并：取更高分，理由去重合并"""
    if ai is None:
        return rule
    if rule is None:
        return ai
    reasons = []
    for r in list(rule.reasons) + list(ai.reasons):
        if r and r not in reasons:
            reasons.append(r)
    score = max(rule.score, ai.score)
    merged = RiskReport(
        score=score,
        level=_level_for(score),
        subs=rule.subs,
        comments=rule.comments,
        ratio=rule.ratio,
        favorites=rule.favorites,
        ratio_base=rule.ratio_base,
        comments_closed=rule.comments_closed,
        recent_comments=rule.recent_comments,
        visible_comments=rule.visible_comments,
        praise_count=rule.praise_count,
        reasons=reasons[:5],
        source='rule+ai',
    )
    return merged
