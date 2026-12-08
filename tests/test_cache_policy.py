"""短命缓存策略测试：页面翻译 / 创意工坊 3 分钟过期，清空与退出立即清理。"""

import os
import sqlite3
import tempfile
import time
import unittest

from shiyi import cache_policy, translate_cache
from shiyi.translation import _translate_cache, purge_translate_cache

try:
    from PySide6.QtCore import QCoreApplication
except ImportError:  # 无 GUI 依赖时跳过定时器用例
    QCoreApplication = None


class CachePolicyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # QTimer 需要事件循环对象才能启动
        cls._app = QCoreApplication.instance() or (
            QCoreApplication([]) if QCoreApplication else None)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='shiyi_cache_')
        translate_cache.set_db_path(os.path.join(self.tmp, 'cache.db'))
        translate_cache.clear()
        _translate_cache.clear()

    def tearDown(self):
        try:
            translate_cache.clear()
            translate_cache.checkpoint()
        except Exception:
            pass
        _translate_cache.clear()

    # ---------- 基础：用途列 ----------

    def test_purpose_is_stored_and_isolated(self):
        translate_cache.put('hello', '你好', 'en', 'zh-CN', purpose='page')
        translate_cache.put('hello', '您好', 'en', 'zh-CN', purpose='workshop')
        translate_cache.put('line', '台词', 'en', 'zh-CN', purpose='vn')

        self.assertEqual(translate_cache.count(), 3)
        self.assertEqual(translate_cache.get('hello', 'en', 'zh-CN', purpose='page'), '你好')
        self.assertEqual(translate_cache.get('hello', 'en', 'zh-CN', purpose='workshop'), '您好')
        # 页面翻译和创意工坊是短命作用域，视觉小说不是
        self.assertEqual(translate_cache.count(('page', 'workshop')), 2)
        self.assertTrue(cache_policy.is_ephemeral('page'))
        self.assertTrue(cache_policy.is_ephemeral('workshop'))
        self.assertFalse(cache_policy.is_ephemeral('vn'))

    def test_flush_only_targets_given_purpose(self):
        translate_cache.put('a', '甲', 'en', 'zh-CN', purpose='page')
        translate_cache.put('b', '乙', 'en', 'zh-CN', purpose='workshop')
        translate_cache.put('c', '丙', 'en', 'zh-CN', purpose='vn')

        removed = cache_policy.flush(('page',))

        self.assertEqual(removed, 1)
        self.assertIsNone(translate_cache.get('a', 'en', 'zh-CN', purpose='page'))
        self.assertEqual(translate_cache.get('b', 'en', 'zh-CN', purpose='workshop'), '乙')
        # 视觉小说的长期缓存必须原样保留
        self.assertEqual(translate_cache.get('c', 'en', 'zh-CN', purpose='vn'), '丙')

    def test_flush_defaults_to_both_ephemeral_scopes(self):
        translate_cache.put('a', '甲', 'en', 'zh-CN', purpose='page')
        translate_cache.put('b', '乙', 'en', 'zh-CN', purpose='workshop')
        translate_cache.put('c', '丙', 'en', 'zh-CN', purpose='vn')

        cache_policy.flush()

        self.assertEqual(translate_cache.count(), 1)
        self.assertEqual(translate_cache.get('c', 'en', 'zh-CN', purpose='vn'), '丙')

    def test_clear_without_purpose_wipes_everything(self):
        translate_cache.put('c', '丙', 'en', 'zh-CN', purpose='vn')
        translate_cache.clear()
        self.assertEqual(translate_cache.count(), 0)

    # ---------- 定时清扫：3 分钟滚动窗口 ----------

    def test_sweep_drops_expired_ephemeral_only(self):
        now = time.time()
        translate_cache.put('old_page', '旧页面', 'en', 'zh-CN', purpose='page')
        translate_cache.put('old_vn', '旧台词', 'en', 'zh-CN', purpose='vn')

        removed = cache_policy.sweep(now=now + cache_policy.EPHEMERAL_TTL_SECONDS + 1)

        self.assertEqual(removed, 1)
        self.assertIsNone(translate_cache.get('old_page', 'en', 'zh-CN', purpose='page'))
        # 视觉小说不参与定时清理
        self.assertEqual(translate_cache.get('old_vn', 'en', 'zh-CN', purpose='vn'), '旧台词')

    def test_sweep_keeps_fresh_entries(self):
        now = time.time()
        translate_cache.put('fresh', '新译文', 'en', 'zh-CN', purpose='workshop')

        removed = cache_policy.sweep(now=now + cache_policy.EPHEMERAL_TTL_SECONDS - 5)

        self.assertEqual(removed, 0)
        self.assertEqual(
            translate_cache.get('fresh', 'en', 'zh-CN', purpose='workshop'), '新译文')

    def test_janitor_interval_is_three_minutes(self):
        self.assertEqual(cache_policy.EPHEMERAL_TTL_SECONDS, 180)
        self.assertEqual(cache_policy.SWEEP_INTERVAL_MS, 180000)

        janitor = cache_policy.CacheJanitor()
        self.assertEqual(janitor.interval(), 180000)
        self.assertFalse(janitor.is_active())
        janitor.start()
        self.assertTrue(janitor.is_active())
        janitor.stop()
        self.assertFalse(janitor.is_active())

    # ---------- 内存单句缓存 ----------

    def test_memory_cache_purge_by_purpose_and_age(self):
        now = time.time()
        _translate_cache['page|en|zh-CN|foo'] = ('页面译文', now - 200)
        _translate_cache['vn|en|zh-CN|bar'] = ('台词译文', now - 200)
        _translate_cache['workshop|en|zh-CN|baz'] = ('工坊译文', now)

        removed = purge_translate_cache(('page', 'workshop'),
                                        cache_policy.EPHEMERAL_TTL_SECONDS, now=now)

        self.assertEqual(removed, 1)
        self.assertIn('vn|en|zh-CN|bar', _translate_cache)
        self.assertIn('workshop|en|zh-CN|baz', _translate_cache)  # 刚写入，未过期
        self.assertNotIn('page|en|zh-CN|foo', _translate_cache)

    # ---------- 老库迁移 ----------

    def test_legacy_db_without_purpose_column_is_migrated(self):
        legacy = os.path.join(self.tmp, 'legacy.db')
        conn = sqlite3.connect(legacy)
        conn.execute(
            'CREATE TABLE cache (text_hash TEXT, src_lang TEXT, dest_lang TEXT, '
            'original TEXT, translated TEXT, created_at REAL, '
            'PRIMARY KEY (text_hash, src_lang, dest_lang))')
        conn.execute(
            'INSERT INTO cache VALUES (?, ?, ?, ?, ?, ?)',
            (translate_cache._hash_text('legacy'), 'en', 'zh-CN',
             'legacy', '老译文', time.time()))
        conn.commit()
        conn.close()

        translate_cache.set_db_path(legacy)

        # 历史行仍可命中，新写入可以带用途并被精确清理
        self.assertEqual(translate_cache.get('legacy', 'en', 'zh-CN'), '老译文')
        translate_cache.put('new', '新译文', 'en', 'zh-CN', purpose='page')
        self.assertEqual(translate_cache.count(('page',)), 1)
        cache_policy.flush(('page',))
        self.assertEqual(translate_cache.count(('page',)), 0)
        self.assertEqual(translate_cache.get('legacy', 'en', 'zh-CN'), '老译文')


class CacheRobustnessTest(unittest.TestCase):
    """边界与故障：作用域写法、目录、分块、锁库、损坏库。"""

    @classmethod
    def setUpClass(cls):
        cls._app = QCoreApplication.instance() or (
            QCoreApplication([]) if QCoreApplication else None)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='shiyi_robust_')
        translate_cache.set_db_path(os.path.join(self.tmp, 'cache.db'))
        translate_cache.clear()
        _translate_cache.clear()

    def tearDown(self):
        try:
            translate_cache.clear()
            translate_cache.checkpoint()
        except Exception:
            pass
        _translate_cache.clear()

    def test_scope_accepts_plain_string(self):
        translate_cache.put('p', '页', 'en', 'zh-CN', purpose='page')
        translate_cache.put('w', '坊', 'en', 'zh-CN', purpose='workshop')
        self.assertEqual(translate_cache.count('page'), 1)
        self.assertEqual(cache_policy.flush('workshop'), 1)
        self.assertEqual(translate_cache.count(('workshop',)), 0)
        self.assertEqual(translate_cache.count(('page',)), 1)

    def test_nested_directory_is_created(self):
        deep = os.path.join(self.tmp, 'a', 'b', 'c', 'cache.db')
        translate_cache.set_db_path(deep)
        translate_cache.put('x', '叉', 'en', 'zh-CN', purpose='page')
        self.assertTrue(os.path.exists(deep))
        self.assertEqual(translate_cache.get('x', 'en', 'zh-CN', purpose='page'), '叉')

    def test_large_batch_is_chunked(self):
        texts = ['seg-%d' % i for i in range(2500)]
        cached, missed = translate_cache.get_batch(texts, 'en', 'zh-CN', purpose='page')
        self.assertEqual(len(cached), 2500)
        self.assertEqual(len(missed), 2500)
        translate_cache.put_batch(texts, ['译-%d' % i for i in range(2500)],
                                  'en', 'zh-CN', purpose='page')
        cached, missed = translate_cache.get_batch(texts, 'en', 'zh-CN', purpose='page')
        self.assertEqual(missed, [])
        self.assertEqual(cached[2499], '译-2499')

    def test_locked_database_fails_fast(self):
        """库被独占锁时，清理必须在 1 秒量级返回，不能把界面/退出卡住。"""
        path = translate_cache._CACHE_DB
        translate_cache.put('a', '甲', 'en', 'zh-CN', purpose='page')
        other = sqlite3.connect(path, timeout=1)
        other.execute('BEGIN EXCLUSIVE')
        other.execute(
            'INSERT OR REPLACE INTO cache '
            '(text_hash, src_lang, dest_lang, original, translated, created_at, purpose) '
            "VALUES ('z', 'en', 'zh-CN', 'z', '译', 1, 'page')")
        try:
            start = time.time()
            with self.assertRaises(sqlite3.OperationalError):
                translate_cache.clear(('page',), timeout_ms=400)
            self.assertLess(time.time() - start, 2.5)

            start = time.time()
            cache_policy.flush_on_exit()      # 内部吞异常，限时
            self.assertLess(time.time() - start, 3.0)
        finally:
            other.rollback()
            other.close()
        # 解锁后连接仍可用
        self.assertGreaterEqual(cache_policy.flush(), 1)

    def test_corrupt_database_raises_then_recovers(self):
        bad = os.path.join(self.tmp, 'corrupt.db')
        with open(bad, 'wb') as f:
            f.write(b'not a sqlite database' * 50)
        translate_cache.set_db_path(bad)
        with self.assertRaises(sqlite3.DatabaseError):
            translate_cache.get('a', 'en', 'zh-CN', purpose='page')
        # 换回健康路径后立即可用：坏连接没有被缓存到全局
        translate_cache.set_db_path(os.path.join(self.tmp, 'good.db'))
        translate_cache.put('ok', '好', 'en', 'zh-CN', purpose='page')
        self.assertEqual(translate_cache.get('ok', 'en', 'zh-CN', purpose='page'), '好')

    def test_cleanup_does_not_create_store(self):
        """从未翻译过：退出/定时清理不该凭空建空库文件。"""
        p = os.path.join(self.tmp, 'never_used.db')
        translate_cache.set_db_path(p)
        cache_policy.sweep()
        cache_policy.flush()
        cache_policy.flush_on_exit()
        self.assertFalse(os.path.exists(p))

    def test_unavailable_path_is_silent(self):
        translate_cache.set_db_path(self.tmp)     # 目录不能当数据库
        self.assertEqual(cache_policy.sweep(), 0)
        self.assertEqual(cache_policy.flush(), 0)
        cache_policy.flush_on_exit()              # 不抛


if __name__ == '__main__':
    unittest.main()
