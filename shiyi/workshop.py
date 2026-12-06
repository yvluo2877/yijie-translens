"""Steam 创意工坊 MOD 深度分析

流程：从页面链接里取出 publishedfileid → 调 Steam 公开接口拿这个 MOD 的
官方数据（标题、描述正文、标签、订阅数、更新时间、封禁状态）→ 交给 AI 解读。

为什么不用截图 OCR：
  截图只能拿到当前可见的一屏，折叠起来的长描述、需要滚动才出现的标签
  全都看不到；而且 OCR 会把「1,234 订阅」读成「l,234」、把作者名读错。
  接口返回的是精确原始值，描述还是完整正文。

不抓评论：
  评论需要额外抓 community 页面（国内网络常被阻断），且评论噪声大、
  容易让 AI 编造「玩家都说」这类内容。这里只用 MOD 自身的客观数据。

与 risk.py 的分工：
  - risk.py 只回答「能不能下」，输出 0-100 分 + 至多 3 条理由，用于常驻侧边面板；
  - 本模块只在用户主动点「深度分析」时跑一次，输出完整解读，成本更高但信息量更大。
"""

import html
import json
import re
import time
from datetime import datetime

import requests

from shiyi.api_stats import record as _record_api_call, record_tokens as _record_tokens
from shiyi.i18n import tr

WORKSHOP_SYSTEM_PROMPT = """你是 Steam 创意工坊 MOD 分析助手。用户正在浏览一个创意工坊物品页面，
下面是这个 MOD 的官方接口数据（标题、标签、订阅数、文件大小、更新时间、描述正文等），
所有数字都是精确值，不是识别结果。

请按字段输出：

- title：MOD 名称（原样保留，不要翻译或改写）
- summary：这是什么 MOD、给哪个游戏用、主要功能（2-3 句）
- type：类型与依赖（按标签和描述判断分类、是否需要前置框架 / 依赖 MOD / DLC、单人还是多人可用）
- safety：安全性判断。只看描述正文里有没有可疑要求（关闭杀毒软件、下载外部 exe、
  索要管理员权限、破解补丁、填写账号密码），再结合封禁状态和最后更新时间。
  没有可疑点就说「未发现明显风险」，信息不足就直说，不要编造
- popularity：热度与维护状况。基于订阅数、收藏数、浏览量和最后更新时间，
  说明它是热门还是冷门、是否还在更新。数字要原样引用
- tips：2-4 条使用建议（安装位置、依赖、兼容性、备份存档等），每条一句
- verdict：一句话结论（值得装 / 谨慎 / 别装）

硬性要求：
1. 只依据给定数据推断。数字必须原样引用，不要改写、换算或估算。
2. 没有提供评论数据，禁止编造玩家评价、口碑、「大家都说」这类内容。
3. 数据不足以判断时写「信息不足」，不要猜。
4. 全部用简体中文。
5. 只输出 JSON，不要输出解释、不要加代码块围栏：
{"title":"","summary":"","type":"","safety":"","popularity":"","tips":[""],"verdict":""}"""

# 结果字段的展示顺序与标题（UI 直接用，避免各处重复写中文）
SECTIONS = [
    ('summary', '这是什么'),
    ('type', '类型与依赖'),
    ('safety', '安全性'),
    ('popularity', '热度与维护'),
    ('tips', '使用建议'),
    ('verdict', '结论'),
]

# ---------------- Steam 公开接口 ----------------

# 注意参数名是 publishedfileids（带 s）且必须带下标 [0]，
# 官方文档里写的 publishedfileid[] 会被接口拒为 400。
STEAM_DETAILS_URL = (
    'https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/')


def extract_file_id(text):
    """从创意工坊链接 / steam:// 协议 / 纯数字里取出 publishedfileid。

    支持：
      https://steamcommunity.com/sharedfiles/filedetails/?id=1234567890
      https://steamcommunity.com/workshop/filedetails/?id=1234567890
      steam://url/CommunityFilePage/1234567890
      1234567890
    取不到返回空串。
    """
    if not text:
        return ''
    s = str(text).strip()
    if not s:
        return ''
    patterns = (
        r'filedetails/?\?[^\s]*?\bid=(\d+)',
        r'communityfilepage/(\d+)',
        r'\bid=(\d+)',
    )
    for pat in patterns:
        m = re.search(pat, s, re.I)
        if m:
            return m.group(1)
    # 兜底：整段就是一个数字，或者文本里夹着一个 8-20 位的长数字
    m = re.fullmatch(r'\s*(\d{6,20})\s*', s)
    if m:
        return m.group(1)
    m = re.search(r'(?<!\d)(\d{8,20})(?!\d)', s)
    return m.group(1) if m else ''


def _human_size(n):
    try:
        n = float(n or 0)
    except Exception:
        return '未知'
    if n <= 0:
        return '未知'
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024.0
    return f'{n:.1f} GB'


def _fmt_time(ts):
    try:
        ts = int(ts or 0)
    except Exception:
        return '未知'
    if ts <= 0:
        return '未知'
    return datetime.fromtimestamp(ts).strftime('%Y-%m-%d')


_BB_IMG = re.compile(r'\[img[^\]]*\].*?\[/img\]', re.I | re.S)
_BB_MEDIA = re.compile(r'\[(?:video|previewyoutube)[^\]]*\].*?\[/(?:video|previewyoutube)\]',
                       re.I | re.S)
_BB_URL_EQ = re.compile(r'\[url=[^\]]*\](.*?)\[/url\]', re.I | re.S)
_BB_URL = re.compile(r'\[url\](.*?)\[/url\]', re.I | re.S)
_BB_BULLET = re.compile(r'\[\*\]\s*', re.I)
_BB_BLOCK = re.compile(
    r'\[/?(?:h[1-6]|p|hr|center|left|right|list|olist|table|tr|td|th|noparse|code|quote)\b[^\]]*\]',
    re.I)
_BB_QUOTE = re.compile(r'\[/?quote(?:=[^\]]*)?\]', re.I)
_BB_ANY = re.compile(r'\[/?[a-z][a-z0-9]*(?:=[^\]]*)?\]', re.I)
_HTML_TAG = re.compile(
    r'</?(?:p|br|div|span|b|i|u|s|strong|em|ul|ol|li|h[1-6]|hr|img|a|table|tr|td|th'
    r'|blockquote|font|center|iframe)\b[^>]{0,200}>', re.I)


def clean_bbcode(text):
    """把 Steam 描述里的 BBCode 和夹带的 HTML 清成纯文本。

    Steam 的 description 是 BBCode（[h1]、[b]、[url=]、[list][*]…），
    直接丢给 AI 会让它把标签当成正文的一部分。
    """
    if not text:
        return ''
    s = str(text)
    s = _BB_IMG.sub('（图片）', s)
    s = _BB_MEDIA.sub('（视频）', s)
    s = _BB_URL_EQ.sub(r'\1', s)
    s = _BB_URL.sub(r'\1', s)
    s = _BB_BULLET.sub('\n- ', s)
    # 块级标签要变换行，否则 [h1]A[/h1][b]B[/b] 会粘成 "AB"
    s = _BB_BLOCK.sub('\n', s)
    s = _BB_ANY.sub('', s)
    s = _HTML_TAG.sub('', s)
    s = html.unescape(s)
    # 转义出来的标签（&lt;b&gt;）再删一次
    s = _HTML_TAG.sub('', s)
    s = s.replace('\r\n', '\n').replace('\r', '\n')
    s = re.sub(r'[ \t]{2,}', ' ', s)
    s = re.sub(r'\n[ \t]+', '\n', s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


def _normalize(d):
    """把接口返回的原始 dict 规整成固定字段"""
    tags = []
    for t in (d.get('tags') or []):
        if isinstance(t, dict):
            tag = (t.get('tag') or '').strip()
        else:
            tag = str(t).strip()
        if tag:
            tags.append(tag)
    return {
        'id': str(d.get('publishedfileid') or ''),
        'title': (d.get('title') or '').strip(),
        'description': clean_bbcode(d.get('description') or ''),
        'creator': str(d.get('creator') or ''),
        'app_id': d.get('consumer_app_id') or d.get('creator_app_id') or 0,
        'banned': bool(d.get('banned')),
        'ban_reason': (d.get('ban_reason') or '').strip(),
        'file_size': int(d.get('file_size') or 0),
        'subscriptions': int(d.get('subscriptions') or 0),
        'favorited': int(d.get('favorited') or 0),
        'views': int(d.get('views') or 0),
        'time_created': int(d.get('time_created') or 0),
        'time_updated': int(d.get('time_updated') or 0),
        'tags': tags,
        'filename': (d.get('filename') or '').strip(),
    }


def fetch_details(file_id, timeout=12, retries=2):
    """调 Steam 公开接口拿单个 MOD 的详情。

    返回 {'ok': True, 'detail': {...}} 或 {'ok': False, 'error': '中文说明'}。
    代理偶尔会抛 ProxyError / 超时，所以默认重试 2 次。
    """
    file_id = str(file_id or '').strip()
    if not re.fullmatch(r'\d{1,20}', file_id):
        return {'ok': False, 'error': tr('物品 ID 不合法，请粘贴完整的创意工坊链接')}

    payload = {'itemcount': 1, 'publishedfileids[0]': file_id}
    last_err = ''
    for attempt in range(retries + 1):
        try:
            resp = requests.post(STEAM_DETAILS_URL, data=payload, timeout=timeout)
            if resp.status_code != 200:
                last_err = tr('接口返回 {code}', code=resp.status_code)
            else:
                data = resp.json()
                details = (data.get('response') or {}).get('publishedfiledetails') or []
                if not details:
                    return {'ok': False,
                            'error': tr('Steam 没有返回这个物品，请确认链接是否正确')}
                d = details[0]
                code = d.get('result')
                if code == 9:
                    return {'ok': False,
                            'error': tr('找不到这个物品，可能已被作者删除或设为私密')}
                if code != 1:
                    return {'ok': False,
                            'error': tr('Steam 接口返回异常（代码 {code}）', code=code)}
                return {'ok': True, 'detail': _normalize(d)}
        except requests.Timeout:
            last_err = tr('请求超时')
        except Exception as exc:
            last_err = str(exc)[:100]
        if attempt < retries:
            time.sleep(0.6 * (attempt + 1))
    return {'ok': False, 'error': tr('连接 Steam 失败：{err}', err=last_err or tr('网络不可用'))}


def build_context(detail):
    """把规整后的字段拼成给 AI 的结构化文本（一行一条，便于模型对齐）"""
    lines = []
    if detail.get('title'):
        lines.append(f'MOD 名称：{detail["title"]}')
    if detail.get('app_id'):
        lines.append(f'适用游戏（Steam AppID）：{detail["app_id"]}')
    if detail.get('tags'):
        lines.append('分类标签：' + '、'.join(detail['tags']))
    else:
        lines.append('分类标签：（作者未设置）')
    if detail.get('creator'):
        lines.append(f'作者 SteamID：{detail["creator"]}')
    lines.append(f'文件大小：{_human_size(detail.get("file_size"))}')
    lines.append(
        f'订阅数：{detail.get("subscriptions", 0)}'
        f'｜收藏数：{detail.get("favorited", 0)}'
        f'｜浏览量：{detail.get("views", 0)}')
    lines.append(
        f'创建时间：{_fmt_time(detail.get("time_created"))}'
        f'｜最后更新：{_fmt_time(detail.get("time_updated"))}')
    if detail.get('banned'):
        reason = detail.get('ban_reason') or '未说明'
        lines.append(f'状态：已被 Steam 封禁（原因：{reason}）')
    else:
        lines.append('状态：正常，未被封禁')

    desc = (detail.get('description') or '').strip()
    lines.append('')
    if desc:
        lines.append('描述正文：')
        lines.append(desc)
    else:
        lines.append('描述正文：（作者没有填写）')
    return lines



def _clean(val, limit=600):
    """把 AI 返回的字段规整成干净的字符串"""
    if val is None:
        return ''
    if isinstance(val, (list, tuple)):
        val = ' '.join(str(v) for v in val if str(v).strip())
    text = re.sub(r'\s+', ' ', str(val)).strip()
    return text[:limit]


def analyze(texts, api_key='', base_url='', model='', timeout=45):
    """把创意工坊页面的 OCR 文本交给 AI 做深度解读。

    返回 {'ok': True, 'title':..., 'summary':..., ...}
    或   {'ok': False, 'error': '中文错误说明'}
    """
    texts = [t.strip() for t in (texts or []) if t and t.strip()]
    if not texts:
        return {'ok': False, 'error': tr('没有拿到这个 MOD 的任何信息，请重试')}
    if not model:
        return {'ok': False, 'error': tr('还没有配置 AI 模型，无法做深度分析')}

    context = '\n'.join(texts)
    if len(context) > 9000:
        context = context[:9000] + '\n…（描述过长，以下内容被截断）'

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
            {'role': 'system', 'content': WORKSHOP_SYSTEM_PROMPT},
            {'role': 'user', 'content': '这个 MOD 的 Steam 接口数据：\n\n' + context},
        ],
        'temperature': 0.2,
        'max_tokens': 900,
    }

    try:
        _record_api_call()
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return {'ok': False,
                    'error': f'AI 接口返回 {resp.status_code}：{resp.text[:120]}'}
        data = resp.json()
        _record_tokens(data.get('usage', {}).get('total_tokens', 0))
        content = data['choices'][0]['message']['content'].strip()
        start, end = content.find('{'), content.rfind('}')
        if start < 0 or end <= start:
            return {'ok': False, 'error': tr('AI 返回的内容不是预期的 JSON 格式')}
        obj = json.loads(content[start:end + 1])
    except requests.Timeout:
        return {'ok': False, 'error': tr('AI 响应超时，请稍后重试')}
    except Exception as exc:
        return {'ok': False, 'error': tr('调用 AI 失败：{err}', err=str(exc)[:140])}

    tips = obj.get('tips') or []
    if isinstance(tips, str):
        tips = [tips]
    result = {
        'ok': True,
        'title': _clean(obj.get('title'), 120),
        'summary': _clean(obj.get('summary')),
        'type': _clean(obj.get('type')),
        'safety': _clean(obj.get('safety')),
        'popularity': _clean(obj.get('popularity')),
        'tips': [_clean(t, 200) for t in tips if _clean(t)],
        'verdict': _clean(obj.get('verdict'), 200),
        'raw_texts': len(texts),
    }
    if not any(result[k] for k, _ in SECTIONS if k != 'tips') and not result['tips']:
        return {'ok': False, 'error': tr('AI 没有给出有效内容，请重试')}
    return result


def analyze_detail(detail, api_key='', base_url='', model='', timeout=45):
    """深度分析的完整入口：接口字段 → 结构化文本 → AI 解读"""
    if not detail:
        return {'ok': False, 'error': tr('没有拿到这个 MOD 的信息')}
    if not (detail.get('title') or detail.get('description')):
        return {'ok': False,
                'error': tr('这个物品没有标题和描述，可能不是 MOD 页面（比如截图或视频）')}
    result = analyze(build_context(detail), api_key=api_key,
                     base_url=base_url, model=model, timeout=timeout)
    if result.get('ok'):
        result['title'] = result.get('title') or detail.get('title', '')
        result['file_id'] = detail.get('id', '')
        result['app_id'] = detail.get('app_id', 0)
        result['subscriptions'] = detail.get('subscriptions', 0)
    return result


# ============================================================
# 抓取 + OCR（放在线程里跑，避免卡界面）
# ============================================================


def ocr_page_texts(img, max_width=1600):
    """对整页截图做 OCR，并按阅读顺序（先行后列）重排文本"""
    import cv2
    import numpy as np

    from shiyi.worker import _get_ocr

    if img is None:
        return []
    h, w = img.shape[:2]
    if w > max_width:
        scale = max_width / w
        img = cv2.resize(img, (max_width, max(1, int(h * scale))),
                         interpolation=cv2.INTER_AREA)
    if not img.flags['C_CONTIGUOUS']:
        img = np.ascontiguousarray(img)

    try:
        ocr = _get_ocr()
        result, _ = ocr(img, box_thresh=0.5, unclip_ratio=1.6, text_score=0.4)
    except Exception as exc:
        print(f'[workshop] OCR 失败: {exc}')
        return []

    items = []
    for item in (result or []):
        if not item or len(item) < 2:
            continue
        box, text = item[0], item[1]
        text = str(text).strip()
        if not text:
            continue
        try:
            ys = [float(p[1]) for p in box]
            xs = [float(p[0]) for p in box]
        except Exception:
            continue
        items.append((min(ys), min(xs), text))

    # 同一行（y 相差不到 12px）按 x 排序，整体按行从上到下
    items.sort(key=lambda t: (round(t[0] / 12.0), t[1]))
    return [t[2] for t in items]
