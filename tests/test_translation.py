"""翻译模块单元测试"""

import unittest

from shiyi.translation import split_sentences, is_target_language


class TestSplitSentences(unittest.TestCase):
    def test_short_text(self):
        self.assertEqual(split_sentences('Hello'), ['Hello'])

    def test_no_split_under_limit(self):
        text = 'Hello world. How are you?'
        self.assertEqual(split_sentences(text), [text])

    def test_long_text_split(self):
        text = 'Hello world. ' * 100
        result = split_sentences(text, max_len=480)
        self.assertTrue(len(result) > 1)
        for part in result:
            self.assertTrue(len(part) <= 480)

    def test_chinese_punctuation(self):
        text = '你好世界。 ' * 100
        result = split_sentences(text, max_len=480)
        self.assertTrue(len(result) > 1)


class TestIsTargetLanguage(unittest.TestCase):
    def test_english(self):
        self.assertTrue(is_target_language('Hello', 'en'))

    def test_chinese(self):
        self.assertTrue(is_target_language('你好', 'zh-CN'))

    def test_japanese(self):
        self.assertTrue(is_target_language('こんにちは', 'ja'))

    def test_korean(self):
        self.assertTrue(is_target_language('안녕하세요', 'ko'))

    def test_non_target(self):
        self.assertFalse(is_target_language('你好', 'en'))

    def test_unknown_lang(self):
        self.assertTrue(is_target_language('text', 'xx'))


if __name__ == '__main__':
    unittest.main()
