"""Windows 桌面集成：单实例保护 / 任务栏身份 / 唤起已有窗口。

三件事都在这里，避免散落进业务代码：

1. **单实例**：命名互斥量（``Local\\...``）跟着进程走，进程一退出系统自动
   回收，不会像锁文件那样在崩溃后留下残留。连点两次桌面快捷方式时，第二个
   进程发现互斥量已存在，立刻通知已运行的窗口并退出，不会再叠一扇新窗口。
2. **唤起已有窗口**：第二个进程向所有顶层窗口广播一条自定义消息，主实例的
   原生事件过滤器收到后把窗口从托盘 / 后台 / 翻译状态叫回最前；同时第二个
   进程此时还是用户刚启动的前台进程，顺手调用 ``AllowSetForegroundWindow``
   授权主实例抢前台，避免只闪一下任务栏。
3. **任务栏身份**：通过 ``SetCurrentProcessExplicitAppUserModelID`` 给进程
   一个独立 AppUserModelID。否则用 pythonw 跑源码时，Windows 会把窗口并进
   「Python / IDLE」的任务栏按钮里（图标也是 Python 的），看起来就像
   「软件打开后任务栏里找不到」。
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

APP_USER_MODEL_ID = 'ShiYi.TransLens'
_MUTEX_NAME = 'Local\\ShiYi.TransLens.SingleInstance'
_ACTIVATE_MSG_NAME = 'ShiYi.TransLens.ShowWindow'
_ERROR_ALREADY_EXISTS = 183
_HWND_BROADCAST = 0xFFFF
_ASFW_ANY = 0xFFFFFFFF
_SW_RESTORE = 9

_mutex_handle = None
_activate_msg = 0
_activate_callback = None
_activate_filter = None


def _is_windows():
    return sys.platform == 'win32'


# ============================================================
# 单实例
# ============================================================

def acquire_single_instance():
    """尝试成为唯一实例。

    返回 True：本进程是主实例（或平台不支持，按可运行处理）。
    返回 False：已有实例在运行，调用方应通知它后直接退出。
    """
    global _mutex_handle
    if not _is_windows():
        return True
    if _mutex_handle:
        return True

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    err = ctypes.get_last_error()
    if not handle:
        # 极端情况下系统拒绝创建内核对象：不拦启动，让程序照常打开。
        return True
    if err == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle(handle)
        return False
    _mutex_handle = handle
    return True


def release_single_instance():
    """释放互斥量。自动重启时要在拉起新进程之前调用，否则新进程会被当成第二实例。"""
    global _mutex_handle
    if _mutex_handle and _is_windows():
        try:
            kernel32 = ctypes.WinDLL('kernel32')
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
    _mutex_handle = None


def _activate_message_id():
    """注册（并缓存）唤起消息 id；同一名称在每个进程拿到相同的值。"""
    global _activate_msg
    if _activate_msg or not _is_windows():
        return _activate_msg
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        _activate_msg = int(user32.RegisterWindowMessageW(_ACTIVATE_MSG_NAME))
    except Exception:
        _activate_msg = 0
    return _activate_msg


def notify_existing_instance():
    """让已运行的主实例把窗口叫回前台（不阻塞；失败也不影响第二实例退出）。"""
    if not _is_windows():
        return False
    msg = _activate_message_id()
    if not msg:
        return False
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        # 第二实例由用户点击启动，通常仍有前台权限；授权主实例接管前台。
        user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
        user32.AllowSetForegroundWindow(wintypes.DWORD(_ASFW_ANY))
        user32.PostMessageW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        )
        user32.PostMessageW(
            wintypes.HWND(_HWND_BROADCAST), msg, wintypes.WPARAM(1), wintypes.LPARAM(0),
        )
        return True
    except Exception:
        return False


def install_activate_handler(callback):
    """在主实例安装唤起监听。收到第二实例的广播后经事件循环调用 callback()。"""
    global _activate_callback, _activate_filter
    if not _is_windows() or callback is None:
        return
    msg_id = _activate_message_id()
    if not msg_id:
        return
    from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return

    # 一次广播会送达本进程的每个顶层窗口（Qt 还会建若干隐藏辅助窗口），
    # 用 pending 标记合并成一次回调，避免重复恢复/抢焦点。
    pending = {'flag': False}

    class _ActivateFilter(QAbstractNativeEventFilter):
        def nativeEventFilter(self, event_type, message):
            try:
                if event_type in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == msg_id:
                        cb = _activate_callback
                        if cb is not None and not pending['flag']:
                            pending['flag'] = True

                            def _run():
                                pending['flag'] = False
                                cb = _activate_callback
                                if cb is not None:
                                    cb()
                            QTimer.singleShot(0, _run)
                        return True, 0
            except Exception:
                pass
            return False, 0

    if _activate_filter is not None:
        try:
            app.removeNativeEventFilter(_activate_filter)
        except Exception:
            pass
    _activate_callback = callback
    _activate_filter = _ActivateFilter()
    app.installNativeEventFilter(_activate_filter)


# ============================================================
# 开始菜单快捷方式（任务栏显示“译界”而不是“Python”）
# ============================================================

class _GUID(ctypes.Structure):
    _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD),
                ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ole32 = ctypes.WinDLL('ole32')
        ole32.CLSIDFromString.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(_GUID))
        ole32.CLSIDFromString.restype = ctypes.c_long
        if ole32.CLSIDFromString(text, ctypes.byref(self)) != 0:
            raise OSError('invalid GUID: %s' % text)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [('fmtid', _GUID), ('pid', wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [('vt', wintypes.WORD), ('r1', wintypes.WORD), ('r2', wintypes.WORD),
                ('r3', wintypes.WORD), ('p1', ctypes.c_void_p), ('p2', ctypes.c_void_p)]


def _com_call(ptr, index, restype, argtypes, *args):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])
    return fn(ptr, *args)


def _create_lnk(path, target, args, workdir, icon, desc, aumid):
    """用 ShellLink COM 写一个带 System.AppUserModel.ID 的 .lnk（不依赖 pywin32）。"""
    ole32 = ctypes.WinDLL('ole32', use_last_error=True)
    hr_init = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
    need_uninit = hr_init in (0, 1)
    link = ctypes.c_void_p()
    try:
        clsid = _GUID('{00021401-0000-0000-C000-000000000046}')
        iid_link = _GUID('{000214F9-0000-0000-C000-000000000046}')
        ole32.CoCreateInstance.argtypes = (
            ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
        )
        ole32.CoCreateInstance.restype = ctypes.c_long
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,
                                    ctypes.byref(iid_link), ctypes.byref(link))
        if hr != 0:
            raise OSError('CoCreateInstance failed: 0x%08x' % (hr & 0xffffffff))
        HR, LW = ctypes.c_long, wintypes.LPCWSTR
        for index, value in ((20, target), (11, args), (9, workdir), (7, desc)):
            if _com_call(link, index, HR, (LW,), value) != 0:
                raise OSError('IShellLinkW call %d failed' % index)
        if _com_call(link, 17, HR, (LW, ctypes.c_int), icon, 0) != 0:
            raise OSError('SetIconLocation failed')

        iid_store = _GUID('{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}')
        store = ctypes.c_void_p()
        hr = _com_call(link, 0, HR, (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)),
                       ctypes.byref(iid_store), ctypes.byref(store))
        if hr != 0:
            raise OSError('IPropertyStore unavailable: 0x%08x' % (hr & 0xffffffff))
        try:
            key = _PROPERTYKEY(_GUID('{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}'), 5)
            buf = ctypes.create_unicode_buffer(aumid)
            pv = _PROPVARIANT()
            pv.vt = 31  # VT_LPWSTR
            pv.p1 = ctypes.cast(buf, ctypes.c_void_p)
            if _com_call(store, 6, HR,
                         (ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)),
                         ctypes.byref(key), ctypes.byref(pv)) != 0:
                raise OSError('IPropertyStore.SetValue failed')
            if _com_call(store, 7, HR, ()) != 0:
                raise OSError('IPropertyStore.Commit failed')
        finally:
            _com_call(store, 2, wintypes.ULONG, ())

        iid_file = _GUID('{0000010B-0000-0000-C000-000000000046}')
        persist = ctypes.c_void_p()
        hr = _com_call(link, 0, HR, (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)),
                       ctypes.byref(iid_file), ctypes.byref(persist))
        if hr != 0:
            raise OSError('IPersistFile unavailable: 0x%08x' % (hr & 0xffffffff))
        try:
            if _com_call(persist, 6, HR, (LW, wintypes.BOOL), path, True) != 0:
                raise OSError('IPersistFile.Save failed')
        finally:
            _com_call(persist, 2, wintypes.ULONG, ())
    finally:
        if link:
            _com_call(link, 2, wintypes.ULONG, ())
        if need_uninit:
            ole32.CoUninitialize()


def start_menu_shortcut_path():
    appdata = os.environ.get('APPDATA')
    if not appdata:
        return None
    return os.path.join(appdata, 'Microsoft', 'Windows', 'Start Menu',
                        'Programs', '译界.lnk')


def ensure_start_menu_shortcut():
    """首次运行在开始菜单建一个「译界」快捷方式（带 AppUserModelID）。

    Windows 任务栏靠“开始菜单/固定快捷方式 + AppUserModelID”解析应用的显示名
    和图标；没有它，即使设了进程 AUMID，按钮标题仍是 pythonw 的 “Python”。
    建好后通知 Shell 刷新；快捷方式已存在时直接跳过，不拖慢后续启动。
    """
    if not _is_windows():
        return None
    path = start_menu_shortcut_path()
    if not path:
        return None
    if os.path.isfile(path):
        return path
    try:
        from shiyi.config import PROJECT_ROOT, RES_DIR
        exe = sys.executable
        if getattr(sys, 'frozen', False):
            args = '--setup-ai'
        else:
            if os.path.basename(exe).lower() == 'python.exe':
                pyw = os.path.join(os.path.dirname(exe), 'pythonw.exe')
                if os.path.isfile(pyw):
                    exe = pyw
            args = '-m shiyi --setup-ai'
        icon = os.path.join(RES_DIR, 'assets', 'logo.ico')
        if not os.path.isfile(icon):
            icon = exe
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _create_lnk(path, exe, args, PROJECT_ROOT, icon,
                    '译界 TransLens - 实时屏幕翻译', APP_USER_MODEL_ID)
        try:
            shell32 = ctypes.WinDLL('shell32', use_last_error=True)
            shell32.SHChangeNotify.argtypes = (
                ctypes.c_long, wintypes.UINT, wintypes.LPCWSTR, wintypes.LPCWSTR,
            )
            shell32.SHChangeNotify(0x00000002, 0x0005, path, None)  # SHCNE_CREATE, SHCNF_PATHW
        except Exception:
            pass
        return path
    except Exception:
        return None


# ============================================================
# 任务栏身份 / 窗口置前
# ============================================================

def set_app_user_model_id(app_id=APP_USER_MODEL_ID):
    """给当前进程独立的 AppUserModelID：任务栏按自己的图标与标题单独成组。"""
    if not _is_windows():
        return False
    try:
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = (wintypes.LPCWSTR,)
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        return shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except Exception:
        return False


def bring_widget_to_front(widget):
    """把 Qt 顶层窗口恢复显示并提到最前（托盘恢复 / 二次启动唤起共用）。"""
    if widget is None:
        return
    widget.showNormal()
    widget.raise_()
    widget.activateWindow()
    if not _is_windows():
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.ShowWindow(wintypes.HWND(hwnd), _SW_RESTORE)
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
    except Exception:
        pass
