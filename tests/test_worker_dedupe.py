"""AI 批量翻译前的文本去重：同一屏重复文本只请求一次。"""

import unittest

from shiyi.worker import dedupe_texts


class DedupeTextsTest(unittest.TestCase):

    def test_removes_duplicates_keeping_order(self):
        texts = ['Shop', 'Story', 'Shop', 'Menu', 'Story', 'Shop']
        self.assertEqual(dedupe_texts(texts), ['Shop', 'Story', 'Menu'])

    def test_no_duplicates_unchanged(self):
        texts = ['Shop', 'Story', 'Menu']
        self.assertEqual(dedupe_texts(texts), texts)

    def test_empty_input(self):
        self.assertEqual(dedupe_texts([]), [])

    def test_duplicates_in_one_screen_cost_one_request(self):
        """9 个重复的按钮文本，只需 1 段进模型（省 8 段 token）。"""
        texts = ['Subscribe'] * 9
        self.assertEqual(len(texts), 9)
        self.assertEqual(dedupe_texts(texts), ['Subscribe'])


if __name__ == '__main__':
    unittest.main()
