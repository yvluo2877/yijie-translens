"""三种翻译用途的模式画像测试。"""

import unittest

from shiyi.config import config, active_purpose
from shiyi.mode_profile import (
    PURPOSES,
    build_system_prompt,
    get_profile,
    normalize_purpose,
    risk_analysis_enabled,
    should_run_risk_analysis,
    translation_options,
)


class TestModeProfile(unittest.TestCase):
    def tearDown(self):
        # 恢复测试可能改动的配置项
        config['workshop_mode'] = getattr(self, '_workshop', False)
        config['translation_purpose'] = getattr(self, '_purpose', 'page')

    def test_all_purposes_have_profiles(self):
        for purpose in PURPOSES:
            profile = get_profile(purpose)
            self.assertTrue(profile['system_prompt'])
            self.assertTrue(profile['batch_system_prompt'])

    def test_normalize_invalid(self):
        self.assertEqual(normalize_purpose(None), 'page')
        self.assertEqual(normalize_purpose('unknown'), 'page')
        self.assertEqual(normalize_purpose('vn'), 'vn')
        self.assertEqual(normalize_purpose('workshop'), 'workshop')

    def test_prompts_are_scene_specific(self):
        vn = build_system_prompt('vn', 'English', 'Simplified Chinese')
        page = build_system_prompt('page', 'English', 'Simplified Chinese')
        workshop = build_system_prompt('workshop', 'English', 'Simplified Chinese')
        self.assertIn('口语', vn)
        self.assertIn('按钮', page)
        self.assertIn('MOD', workshop)
        self.assertNotIn('{src}', vn)
        self.assertNotIn('{dest}', vn)
        self.assertIn('English', vn)
        self.assertIn('Simplified Chinese', vn)

    def test_batch_prompt_keeps_line_numbers(self):
        for purpose in PURPOSES:
            prompt = build_system_prompt(purpose, 'English', 'Chinese', batch=True)
            self.assertIn('行号', prompt)

    def test_risk_only_for_workshop(self):
        self.assertFalse(risk_analysis_enabled('vn'))
        self.assertFalse(risk_analysis_enabled('page'))
        self.assertTrue(risk_analysis_enabled('workshop'))
        self.assertFalse(risk_analysis_enabled('unknown'))

    def test_risk_respects_panel_switch(self):
        self.assertTrue(should_run_risk_analysis('workshop', True))
        self.assertFalse(should_run_risk_analysis('workshop', False))
        self.assertFalse(should_run_risk_analysis('vn', True))
        self.assertFalse(should_run_risk_analysis('page', True))

    def test_temperature(self):
        self.assertGreater(
            translation_options('vn')['temperature'],
            translation_options('page')['temperature'],
        )

    def test_active_purpose_workshop_override(self):
        self._workshop = config.get('workshop_mode', False)
        self._purpose = config.get('translation_purpose', 'page')
        config['workshop_mode'] = True
        config['translation_purpose'] = 'vn'
        self.assertEqual(active_purpose(), 'workshop')
        config['workshop_mode'] = False
        config['translation_purpose'] = 'vn'
        self.assertEqual(active_purpose(), 'vn')
        config['translation_purpose'] = 'bad'
        self.assertEqual(active_purpose(), 'page')


if __name__ == '__main__':
    unittest.main()
