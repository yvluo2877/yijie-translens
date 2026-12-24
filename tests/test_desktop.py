"""桌面集成回归：单实例互斥量与翻译源元数据拆分。"""

import ctypes
import sys
import unittest
from ctypes import wintypes

from shiyi import win_desktop
from shiyi.provider_meta import PROVIDER_META


@unittest.skipUnless(sys.platform == 'win32', 'Windows 桌面集成')
class TestSingleInstance(unittest.TestCase):
    def test_mutex_blocks_second_instance_and_releases(self):
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

        # 抢先用同名互斥量模拟“已有实例在运行”；若有真实实例则跳过，避免干扰。
        holder = kernel32.CreateMutexW(None, False, win_desktop._MUTEX_NAME)
        err = ctypes.get_last_error()
        if err == win_desktop._ERROR_ALREADY_EXISTS:
            if holder:
                kernel32.CloseHandle(holder)
            self.skipTest('已有译界实例正在运行')
        self.assertTrue(holder, '无法创建测试互斥量')
        try:
            self.assertFalse(win_desktop.acquire_single_instance())
        finally:
            kernel32.CloseHandle(holder)

        # 外部互斥量释放后，本进程应能重新成为主实例，并能正常释放供重启使用。
        try:
            self.assertTrue(win_desktop.acquire_single_instance())
            self.assertTrue(win_desktop.acquire_single_instance())
        finally:
            win_desktop.release_single_instance()


class TestProviderMeta(unittest.TestCase):
    def test_meta_matches_translation_providers(self):
        from shiyi.translation import PROVIDERS

        self.assertEqual(list(PROVIDER_META), list(PROVIDERS))
        for key, info in PROVIDER_META.items():
            self.assertEqual(set(info), {'name', 'needs_key', 'desc'})
            self.assertTrue(info['name'])
            self.assertTrue(info['desc'])
            self.assertIsInstance(info['needs_key'], bool)
            prov = PROVIDERS[key]
            self.assertEqual(prov['name'], info['name'])
            self.assertEqual(prov['needs_key'], info['needs_key'])
            self.assertEqual(prov['desc'], info['desc'])
            self.assertTrue(callable(prov['func']))


if __name__ == '__main__':
    unittest.main()
