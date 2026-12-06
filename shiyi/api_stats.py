"""进程内 API 调用 / token 计数，仅用于界面提示与调试。

不持久化、不上传，仅统计当前进程启动后的请求次数与 AI 返回的 token 数。
"""

import threading

_lock = threading.Lock()
_stats = {'requests': 0, 'tokens': 0}


def record(tokens=0):
    """记一次 API 请求；tokens 为响应中上报的 total_tokens（未知则 0）。"""
    try:
        n = int(tokens or 0)
    except (TypeError, ValueError):
        n = 0
    with _lock:
        _stats['requests'] += 1
        _stats['tokens'] += max(0, n)


def record_tokens(tokens=0):
    """只累加 token，不增加请求次数（与 record() 配套使用）。"""
    try:
        n = int(tokens or 0)
    except (TypeError, ValueError):
        n = 0
    with _lock:
        _stats['tokens'] += max(0, n)


def snapshot():
    """返回当前计数的副本。"""
    with _lock:
        return dict(_stats)


def reset():
    """开始新一轮翻译时清零，便于确认「一次点击 = 一组请求」。"""
    with _lock:
        _stats['requests'] = 0
        _stats['tokens'] = 0
