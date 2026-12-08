"""验证 AI 翻译真正发送了按用途区分的提示词，并验证缓存作用域。"""

import unittest
from unittest.mock import patch

from shiyi import translation
from shiyi.translate_cache import _hash_text


class _FakeResponse:
    def __init__(self, content):
        self._content = content

    def json(self):
        return {
            'choices': [{'message': {'content': self._content}}],
            'usage': {'total_tokens': 10},
        }


class TestAiPromptWiring(unittest.TestCase):
    def _call(self, purpose, batch=False):
        with patch.object(translation._session, 'post',
                          return_value=_FakeResponse('1. 你好' if batch else '你好')) as post, \
                patch.object(translation, '_record_api_call'), \
                patch.object(translation, '_record_tokens'), \
                patch.object(translation, '_glossary_pre', return_value=('Hello', [])):
            if batch:
                translation.translate_ai_batch(
                    ['Hello'], 'en', 'zh-CN',
                    api_key='x', base_url='https://api.example/v1',
                    model='test-model', purpose=purpose,
                )
            else:
                translation.translate_ai(
                    'Hello', 'en', 'zh-CN',
                    api_key='x', base_url='https://api.example/v1',
                    model='test-model', purpose=purpose,
                )
        payload = post.call_args.kwargs['json']
        return payload

    def test_single_prompt_per_purpose(self):
        vn = self._call('vn')
        page = self._call('page')
        workshop = self._call('workshop')
        self.assertIn('口语', vn['messages'][0]['content'])
        self.assertIn('按钮', page['messages'][0]['content'])
        self.assertIn('MOD', workshop['messages'][0]['content'])
        self.assertGreater(vn['temperature'], page['temperature'])

    def test_batch_prompt_per_purpose(self):
        vn = self._call('vn', batch=True)
        page = self._call('page', batch=True)
        workshop = self._call('workshop', batch=True)
        self.assertIn('行号', vn['messages'][0]['content'])
        self.assertIn('按钮', page['messages'][0]['content'])
        self.assertIn('MOD', workshop['messages'][0]['content'])
        self.assertGreaterEqual(workshop['max_tokens'], 4000)

    def test_cache_key_isolated_by_purpose(self):
        self.assertNotEqual(
            translation._cache_key('Hello', 'en', 'zh-CN', 'vn'),
            translation._cache_key('Hello', 'en', 'zh-CN', 'page'),
        )
        self.assertNotEqual(_hash_text('Hello', 'vn'), _hash_text('Hello', 'page'))
        self.assertEqual(_hash_text('Hello', 'vn'), _hash_text('Hello', 'vn'))


if __name__ == '__main__':
    unittest.main()
