"""翻译结果 SQLite 缓存（优化版）

优化点：
  1. WAL 模式：读写并发不阻塞，读取速度提升 ~3x
  2. 批量查询：IN (...) 一次查询替代 N 次单查
  3. 批量写入：单次事务提交替代逐行 commit
  4. 索引优化：text_hash + src_lang + dest_lang 复合主键
  5. 连接复用：全局单连接 + 线程锁
  6. 自动清理：超过 10000 条时自动淘汰旧数据

缓存生命周期分两类（策略实现在 shiyi/cache_policy.py）：
  - 视觉小说（vn）：文本在剧情里反复出现，命中即长期复用；
  - 页面翻译 / 创意工坊（page / workshop）：屏幕内容和上下文变化快，
    缓存只在短窗口内有效 —— 超过 3 分钟自动失效，退出软件或点「清空」
    时立即清空。这里通过 purpose 列支持「只清某几个用途」的精确清理，
    不会误删视觉小说攒下来的缓存。
"""

import sqlite3
import hashlib
import threading
import os
import time

from shiyi.config import DATA_DIR

_CACHE_DB = os.environ.get('SHIYI_CACHE_DB') or os.path.join(DATA_DIR, 'translate_cache.db')
_lock = threading.Lock()
_conn = None
_MAX_ENTRIES = 10000
_BUSY_TIMEOUT_MS = 5000     # 常规操作的等锁上限
_MAINTENANCE_MS = 400       # 退出/定时清扫的等锁上限：宁可放弃清理也不能卡住界面


def set_db_path(path):
    """切换缓存数据库路径（测试 / 多实例用），会先关闭旧连接。"""
    global _CACHE_DB, _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None
        _CACHE_DB = path


def _apply_busy_timeout(conn, ms):
    """设置等锁超时；ms 为 None 表示保持原值。"""
    if ms is None:
        return
    try:
        conn.execute('PRAGMA busy_timeout=%d' % int(ms))
    except Exception:
        pass


def _get_conn():
    global _conn
    if _conn is not None:
        return _conn
    # 双检锁：后台线程与清扫定时器可能同时首次访问，
    # 不加锁会各自建一条连接（泄漏 + 并发写同一个库），
    # 在 WAL 下表现为间歇性「attempt to write a readonly database」。
    with _lock:
        if _conn is not None:
            return _conn
        # 目录跟着库文件走：测试 / 自定义路径可能在别的目录，不能写死 DATA_DIR
        os.makedirs(os.path.dirname(os.path.abspath(_CACHE_DB)), exist_ok=True)
        conn = sqlite3.connect(_CACHE_DB, check_same_thread=False, timeout=5)
        try:
            # WAL 模式：读写并发不阻塞
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA synchronous=NORMAL')
            conn.execute('PRAGMA cache_size=-64000')  # 64MB cache
            conn.execute('PRAGMA busy_timeout=%d' % _BUSY_TIMEOUT_MS)
            conn.execute('''
                CREATE TABLE IF NOT EXISTS cache (
                    text_hash TEXT,
                    src_lang TEXT,
                    dest_lang TEXT,
                    original TEXT,
                    translated TEXT,
                    created_at REAL DEFAULT (unixepoch('now')),
                    purpose TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (text_hash, src_lang, dest_lang)
                )
            ''')
            # 老库迁移：v3.10 之前没有 purpose 列，补上后历史行 purpose=''
            cols = {row[1] for row in conn.execute('PRAGMA table_info(cache)')}
            if 'purpose' not in cols:
                conn.execute(
                    "ALTER TABLE cache ADD COLUMN purpose TEXT NOT NULL DEFAULT ''")
            conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_hash
                ON cache (text_hash)
            ''')
            conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_purpose_created
                ON cache (purpose, created_at)
            ''')
            conn.commit()
        except Exception:
            # 库文件损坏 / 不可写：别把坏连接留在全局，下次调用重新尝试
            try:
                conn.close()
            except Exception:
                pass
            raise
        _conn = conn
        return _conn


def db_path():
    """当前缓存库绝对路径（诊断 / 测试用）。"""
    return _CACHE_DB


def has_store():
    """缓存库是否真的存在：连接已开，或库文件已经在磁盘上。

    用于「退出 / 定时清扫」这类后台动作：用户一次都没翻译过时，
    不该为了清理而凭空创建一个空缓存文件。
    """
    return _conn is not None or os.path.exists(_CACHE_DB)


def _hash_text(text, purpose=None, provider=None):
    """用途参与哈希：AI 提示词按模式变化，缓存不能跨模式复用。

    引擎也参与哈希：不同引擎对同一句话的译文不同（DeepL 和百度措辞不一样），
    切换引擎后必须重新翻，不能命中上一个引擎留下的旧译文。
    """
    raw = text
    if provider:
        raw = f'{provider}\x00{raw}'
    if purpose:
        raw = f'{purpose}\x00{raw}'
    return hashlib.md5(raw.encode('utf-8')).hexdigest()


def get(text, src_lang, dest_lang, purpose=None, provider=None):
    """查询缓存，命中返回译文，未命中返回 None"""
    conn = _get_conn()
    h = _hash_text(text, purpose, provider)
    with _lock:
        cur = conn.execute(
            'SELECT translated FROM cache WHERE text_hash=? AND src_lang=? AND dest_lang=?',
            (h, src_lang, dest_lang)
        )
        row = cur.fetchone()
    return row[0] if row else None


def get_batch(texts, src_lang, dest_lang, purpose=None, provider=None):
    """批量查询缓存（优化版：IN 一次查询）

    purpose 用于隔离不同翻译用途的 AI 译文；provider 用于隔离不同翻译引擎。
    为 None 时沿用旧缓存。
    Returns:
        (cached_list, missed_indices) - 已缓存的译文列表 + 未命中的索引列表
    """
    if not texts:
        return [], []

    conn = _get_conn()
    cached = [None] * len(texts)
    missed = []

    # 构建 hash → 原索引映射
    hash_to_indices = {}
    hash_list = []
    for i, text in enumerate(texts):
        h = _hash_text(text, purpose, provider)
        hash_list.append(h)
        if h not in hash_to_indices:
            hash_to_indices[h] = []
        hash_to_indices[h].append(i)

    # 批量查询：IN (...)
    if not hash_list:
        return cached, missed

    # 分块查询：SQLite 的 SQL 变量个数有上限（旧版本 999），
    # OCR 一帧文本极多时一次 IN 会直接报错，按 800 分块更稳。
    with _lock:
        for start in range(0, len(hash_list), 800):
            chunk = hash_list[start:start + 800]
            placeholders = ','.join('?' * len(chunk))
            cur = conn.execute(
                f'SELECT text_hash, translated FROM cache '
                f'WHERE text_hash IN ({placeholders}) AND src_lang=? AND dest_lang=?',
                chunk + [src_lang, dest_lang]
            )
            for row in cur.fetchall():
                h, translated = row[0], row[1]
                for idx in hash_to_indices.get(h, []):
                    cached[idx] = translated

    # 找出未命中的索引
    for i, val in enumerate(cached):
        if val is None:
            missed.append(i)

    return cached, missed


def put(text, translated, src_lang, dest_lang, purpose=None, provider=None):
    """写入缓存"""
    if not translated or translated == text:
        return
    conn = _get_conn()
    h = _hash_text(text, purpose, provider)
    now = time.time()
    with _lock:
        try:
            conn.execute(
                'INSERT OR REPLACE INTO cache '
                '(text_hash, src_lang, dest_lang, original, translated, created_at, purpose) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)',
                (h, src_lang, dest_lang, text, translated, now, purpose or '')
            )
            conn.commit()
        except Exception:
            _safe_rollback(conn)
            raise
        _maybe_cleanup(conn)


def put_batch(texts, translations, src_lang, dest_lang, purpose=None, provider=None):
    """批量写入缓存（优化版：单次事务 + executemany）"""
    if not texts:
        return
    conn = _get_conn()
    now = time.time()
    rows = []
    for text, translated in zip(texts, translations):
        if translated and translated != text:
            h = _hash_text(text, purpose, provider)
            rows.append((h, src_lang, dest_lang, text, translated, now,
                         purpose or ''))

    if not rows:
        return

    with _lock:
        try:
            conn.executemany(
                'INSERT OR REPLACE INTO cache '
                '(text_hash, src_lang, dest_lang, original, translated, created_at, purpose) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)',
                rows
            )
            conn.commit()
        except Exception:
            _safe_rollback(conn)
            raise
        _maybe_cleanup(conn)


def _maybe_cleanup(conn):
    """自动清理：超过最大条目时，删除最旧的 20%"""
    try:
        cur = conn.execute('SELECT COUNT(*) FROM cache')
        count = cur.fetchone()[0]
        if count > _MAX_ENTRIES:
            remove_count = int(count * 0.2)
            conn.execute(
                'DELETE FROM cache WHERE rowid IN ('
                'SELECT rowid FROM cache ORDER BY created_at ASC LIMIT ?)',
                (remove_count,)
            )
            conn.commit()
    except Exception:
        pass


def clear(purposes=None, timeout_ms=None):
    """清空缓存。

    purposes 为 None 时清空整表（恢复出厂设置用）；传入用途（元组或单个字符串）
    时只清这些用途的条目，视觉小说攒下来的缓存不会被带走。
    timeout_ms 用于退出/定时清扫这类「宁可放弃也不卡界面」的场景。
    """
    conn = _get_conn()
    purposes = _scopes(purposes)
    with _lock:
        _apply_busy_timeout(conn, timeout_ms)
        try:
            if purposes:
                clause, values = _purpose_clause(purposes)
                cur = conn.execute(f'DELETE FROM cache WHERE {clause}', values)
            else:
                cur = conn.execute('DELETE FROM cache')
            conn.commit()
            return max(0, cur.rowcount or 0)
        except Exception:
            _safe_rollback(conn)
            raise
        finally:
            _apply_busy_timeout(conn, _BUSY_TIMEOUT_MS if timeout_ms is not None else None)


def purge_expired(ttl_seconds, purposes=None, now=None, timeout_ms=None):
    """删除「写入时间早于 now - ttl」的条目，返回删除条数。

    purposes 为 None 时作用于全部条目；页面翻译 / 创意工坊只清扫自己的作用域。
    这是「每 3 分钟清理一次」的实现：滚动窗口，避免把刚写入的译文误删。
    """
    now = time.time() if now is None else now
    cutoff = now - max(0, float(ttl_seconds))
    conn = _get_conn()
    purposes = _scopes(purposes)
    sql = 'DELETE FROM cache WHERE created_at < ?'
    args = [cutoff]
    if purposes:
        clause, values = _purpose_clause(purposes)
        sql += f' AND {clause}'
        args += values
    with _lock:
        _apply_busy_timeout(conn, timeout_ms)
        try:
            cur = conn.execute(sql, args)
            conn.commit()
            return max(0, cur.rowcount or 0)
        except Exception:
            _safe_rollback(conn)
            raise
        finally:
            _apply_busy_timeout(conn, _BUSY_TIMEOUT_MS if timeout_ms is not None else None)


def count(purposes=None):
    """统计条目数；传 purposes 时只统计这些用途。"""
    conn = _get_conn()
    purposes = _scopes(purposes)
    sql = 'SELECT COUNT(*) FROM cache'
    args = []
    if purposes:
        clause, values = _purpose_clause(purposes)
        sql += f' WHERE {clause}'
        args = values
    with _lock:
        return conn.execute(sql, args).fetchone()[0]


def checkpoint(timeout_ms=None):
    """把 WAL 落盘并截断日志文件，退出前调用可让缓存文件保持紧凑。

    任何失败都吞掉：退出路径不能因为缓存文件被占用而卡住。
    """
    conn = _get_conn()
    with _lock:
        _apply_busy_timeout(conn, timeout_ms)
        try:
            conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except Exception:
            _safe_rollback(conn)
        finally:
            _apply_busy_timeout(conn, _BUSY_TIMEOUT_MS if timeout_ms is not None else None)


def _safe_rollback(conn):
    """失败后回滚，避免连接留着半开事务锁住后续读写。"""
    try:
        conn.rollback()
    except Exception:
        pass


def _scopes(purposes):
    """归一化作用域参数：None / 空 → None；单个字符串 → (字符串,)。"""
    if not purposes:
        return None
    if isinstance(purposes, str):
        return (purposes,)
    return tuple(purposes)


def _purpose_clause(purposes):
    """构造 purpose IN (...) 子句；None 归一化为空串，兼容历史数据。"""
    values = [p or '' for p in purposes]
    return 'purpose IN (%s)' % ','.join('?' * len(values)), values


def stats():
    """返回缓存统计"""
    conn = _get_conn()
    with _lock:
        cur = conn.execute('SELECT COUNT(*) FROM cache')
        count = cur.fetchone()[0]
        cur2 = conn.execute('SELECT SUM(LENGTH(translated)) FROM cache')
        size_bytes = cur2.fetchone()[0] or 0
    return {'entries': count, 'size_kb': round(size_bytes / 1024, 1)}
