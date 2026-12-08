"""翻译缓存的生命周期策略。

三种用途对缓存的期望不一样：

  - 视觉小说（vn）：同一句台词会在剧情里反复出现，缓存长期有效，只按
    容量淘汰，不参与定时清理；
  - 页面翻译（page）：点一次悬浮球、截屏翻一次，界面文字和上下文随时变；
  - 创意工坊（workshop）：同上，且商店页 / MOD 描述更新频繁。

所以 page / workshop 的 AI 译文缓存做成「短命缓存」：只在短窗口内复用，
用来吃掉同一屏里的重复文本和短时间内的重复点按 —— 这部分才是真正省额度
的地方；超过窗口就丢掉，让下一次翻译重新交给模型按当前上下文判断，避免
拿几分钟前（甚至上一个界面）的旧译文糊在新画面上。

三个清理时机：
  1. 每 3 分钟清扫一次：删掉 3 分钟前写入的 page / workshop 条目
     （滚动窗口，不是整表清空，刚写入的译文不会被误删）；
  2. 点译文页的「清空」：立即清空当前用途的缓存；
  3. 退出软件 / 离开当前用途：立即清空这两个用途的缓存。

清理只作用于 page / workshop 两个作用域，视觉小说的缓存不受影响。
"""

from PySide6.QtCore import QObject, QTimer, Signal

EPHEMERAL_PURPOSES = ('page', 'workshop')
EPHEMERAL_TTL_SECONDS = 180          # 短命缓存有效期：3 分钟
SWEEP_INTERVAL_MS = EPHEMERAL_TTL_SECONDS * 1000

# 清理路径的等锁上限（毫秒）。缓存文件可能被第二实例 / 杀软占用，
# 此时宁可跳过本次清理，也不能让退出或界面卡住十几秒。
SWEEP_TIMEOUT_MS = 400
FLUSH_TIMEOUT_MS = 800
EXIT_TIMEOUT_MS = 400


def is_ephemeral(purpose):
    """该用途是否使用短命缓存（页面翻译 / 创意工坊）。"""
    return purpose in EPHEMERAL_PURPOSES


def _store_ready():
    """缓存库是否已存在；从未翻译过时不为清理而新建文件。"""
    try:
        from shiyi import translate_cache
        return translate_cache.has_store()
    except Exception:
        return False


def sweep(now=None):
    """清扫一次：删除 page / workshop 中超过 3 分钟的条目。

    返回删除条数。任何异常都吞掉——缓存清理失败不该影响翻译主流程。
    """
    removed = 0
    try:
        from shiyi import translate_cache
        if _store_ready():
            removed = translate_cache.purge_expired(
                EPHEMERAL_TTL_SECONDS, EPHEMERAL_PURPOSES, now=now,
                timeout_ms=SWEEP_TIMEOUT_MS)
    except Exception:
        pass
    try:
        from shiyi.translation import purge_translate_cache
        purge_translate_cache(EPHEMERAL_PURPOSES, EPHEMERAL_TTL_SECONDS, now=now)
    except Exception:
        pass
    return removed


def flush(purposes=None):
    """立即清空短命缓存；purposes 可指定只清某一个用途（如离开创意工坊）。

    返回删除条数。
    """
    if isinstance(purposes, str):
        scopes = (purposes,)
    elif purposes:
        scopes = tuple(purposes)
    else:
        scopes = EPHEMERAL_PURPOSES
    removed = 0
    try:
        from shiyi import translate_cache
        if _store_ready():
            removed = translate_cache.clear(scopes, timeout_ms=FLUSH_TIMEOUT_MS)
    except Exception:
        pass
    try:
        from shiyi.translation import purge_translate_cache
        purge_translate_cache(scopes)
    except Exception:
        pass
    return removed


def flush_on_exit():
    """退出软件前调用：清空短命缓存并把 WAL 落盘，缓存文件保持紧凑。"""
    flush()
    if not _store_ready():
        return
    try:
        from shiyi import translate_cache
        translate_cache.checkpoint(timeout_ms=EXIT_TIMEOUT_MS)
    except Exception:
        pass


class CacheJanitor(QObject):
    """定时清扫器：每 3 分钟清一次 page / workshop 的过期条目。

    挂在主窗口上随之创建，窗口隐藏到托盘时定时器仍在跑——用户不在界面上，
    也照样维持「短命缓存不过期复用」的承诺。
    """

    swept = Signal(int)

    def __init__(self, parent=None, interval_ms=SWEEP_INTERVAL_MS):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(int(interval_ms))
        self._timer.timeout.connect(self._on_tick)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def is_active(self):
        return self._timer.isActive()

    def interval(self):
        return self._timer.interval()

    def _on_tick(self):
        removed = sweep()
        if removed:
            self.swept.emit(removed)
