"""回归用例：v3.20 代码审查发现的缺陷修复后的行为锁定。

这些用例覆盖的都是「测试盲区」——原有 41 个用例全绿，但下面每一条
在修复前都是坏的。改动相关代码时务必让它们继续通过。
"""

import os
import tempfile
import unittest

from shiyi.worker import (
    _should_translate, _count_scripts, _is_already_dest,
    dedupe_texts,
)
from shiyi.translation import (
    _parse_batch_response, _cache_key, split_sentences, is_target_language,
)
from shiyi import translate_cache


class TestLanguageFilter(unittest.TestCase):
    """语言判定：中日共用汉字码位，靠假名消歧"""

    def test_japanese_with_kanji_still_translated(self):
        """日文→中文：含汉字的日文句子必须翻译（修复前被判成「已是中文」跳过）"""
        for text in ('東京に行く', 'あなたは本当に強い', '攻撃力', 'HPが回復した'):
            self.assertTrue(_should_translate(text, 'ja', 'zh-CN'),
                            '日文含汉字被误判跳过：%r' % text)

    def test_japanese_kanji_only_line(self):
        """纯汉字的日文行（游戏专有名词）也要翻"""
        self.assertTrue(_should_translate('攻撃力', 'ja', 'zh-CN'))
        self.assertTrue(_should_translate('魔法使い', 'ja', 'zh-CN'))

    def test_chinese_not_retranslated(self):
        """已经是中文的不该再翻（省 API）"""
        for text in ('订阅', '开始游戏', '你 好'):
            self.assertFalse(_should_translate(text, 'zh-CN', 'zh-CN'),
                             '中文被重复翻译：%r' % text)

    def test_screen_kana_hint_rescues_kanji_only_line(self):
        """整屏出现假名时，纯汉字行也按日文算（不当作中文跳过）"""
        self.assertTrue(_should_translate('攻撃力', 'ja', 'zh-CN', kana_hint=True))

    def test_english_source_to_chinese(self):
        """英文→中文正常工作"""
        for text in ('Subscribe', 'Hello', 'Steam 社区'):
            self.assertTrue(_should_translate(text, 'en', 'zh-CN'))

    def test_latin_family_pair_is_translatable(self):
        """拉丁字母系互转此前全部不翻译（dest_count 走了 len(text) 兜底）"""
        for src, dest, text in (('en', 'fr', 'Hello world'),
                                ('en', 'de', 'Guten Tag'),
                                ('en', 'es', 'Hola mundo'),
                                ('ja', 'fr', 'こんにちは')):
            self.assertTrue(_should_translate(text, src, dest),
                            '%s→%s 未翻译：%r' % (src, dest, text))

    def test_auto_mode(self):
        """auto：非目标语言都翻，目标语言不翻"""
        self.assertTrue(_should_translate('Subscribe', 'auto', 'zh-CN'))
        self.assertTrue(_should_translate('東京に行く', 'auto', 'zh-CN'))
        self.assertFalse(_should_translate('你好', 'auto', 'zh-CN'))

    def test_count_scripts_separates_han_and_kana(self):
        """汉字与假名必须分开统计（共用码位）"""
        counts = _count_scripts('東京に行く')
        self.assertEqual(counts['han'], 3)   # 東 京 行
        self.assertEqual(counts['kana'], 2)  # に く


class TestBatchResponseParsing(unittest.TestCase):
    """批量翻译响应解析：必须按行号映射，不能按出现顺序"""

    def test_normal_numbered(self):
        self.assertEqual(
            _parse_batch_response('1. 你好世界\n2. 再见朋友', 2),
            ['你好世界', '再见朋友'])

    def test_preamble_line_does_not_shift(self):
        """模型加一句开场白，整批译文不能因此错位一行"""
        content = '以下是翻译结果：\n1. 你好世界\n2. 再见朋友'
        self.assertEqual(_parse_batch_response(content, 2),
                         ['你好世界', '再见朋友'])

    def test_english_preamble(self):
        content = 'Here is the translation:\n1. 你好世界\n2. 再见朋友'
        self.assertEqual(_parse_batch_response(content, 2),
                         ['你好世界', '再见朋友'])

    def test_out_of_order_numbers(self):
        """模型乱序返回时，按行号还原而不是按出现顺序"""
        content = '2. 再见朋友\n1. 你好世界'
        self.assertEqual(_parse_batch_response(content, 2),
                         ['你好世界', '再见朋友'])

    def test_code_fence(self):
        content = '```\n1. 你好世界\n2. 再见朋友\n```'
        self.assertEqual(_parse_batch_response(content, 2),
                         ['你好世界', '再见朋友'])

    def test_no_numbers_fallback(self):
        self.assertEqual(_parse_batch_response('你好世界\n再见朋友', 2),
                         ['你好世界', '再见朋友'])

    def test_truncated_output_gives_empty_tail(self):
        """输出被截断时，缺失的行留空（好过错位）"""
        self.assertEqual(_parse_batch_response('1. 你好世界\n2. 再见朋友', 3),
                         ['你好世界', '再见朋友', ''])


class TestCacheIsolation(unittest.TestCase):
    """缓存隔离：用途 + 引擎都要进键"""

    def test_provider_in_memory_cache_key(self):
        """不同引擎的缓存键必须不同（修复前切换引擎仍命中旧译文）"""
        k_baidu = _cache_key('Subscribe', 'en', 'zh-CN', '', provider='baidu')
        k_youdao = _cache_key('Subscribe', 'en', 'zh-CN', '', provider='youdao')
        self.assertNotEqual(k_baidu, k_youdao)

    def test_purpose_still_isolated(self):
        k_page = _cache_key('Hello', 'en', 'zh-CN', 'page', provider='ai')
        k_vn = _cache_key('Hello', 'en', 'zh-CN', 'vn', provider='ai')
        self.assertNotEqual(k_page, k_vn)

    def test_provider_in_persistent_cache(self):
        """持久缓存同样按引擎隔离"""
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'cache.db')
            translate_cache.set_db_path(db)
            try:
                translate_cache.clear()
                translate_cache.put('Subscribe', '订阅', 'en', 'zh-CN',
                                    provider='baidu')
                self.assertIsNotNone(
                    translate_cache.get('Subscribe', 'en', 'zh-CN',
                                        provider='baidu'))
                self.assertIsNone(
                    translate_cache.get('Subscribe', 'en', 'zh-CN',
                                        provider='youdao'))
            finally:
                translate_cache.set_db_path(
                    os.path.join(os.path.dirname(os.path.dirname(
                        os.path.abspath(__file__))), 'data',
                        'translate_cache.db'))


class TestExistingBehaviour(unittest.TestCase):
    """原有行为不能被改坏"""

    def test_split_sentences(self):
        self.assertEqual(split_sentences('Hello'), ['Hello'])

    def test_is_target_language(self):
        self.assertTrue(is_target_language('Hello', 'en'))
        self.assertTrue(is_target_language('你好', 'zh-CN'))
        self.assertTrue(is_target_language('こんにちは', 'ja'))
        self.assertFalse(is_target_language('你好', 'en'))

    def test_dedupe_texts(self):
        self.assertEqual(
            dedupe_texts(['Shop', 'Story', 'Shop']),
            ['Shop', 'Story'])


if __name__ == '__main__':
    unittest.main()
