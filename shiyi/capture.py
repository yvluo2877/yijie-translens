"""屏幕截图与窗口枚举（Windows）"""

import ctypes
import hashlib
import os
import threading
from ctypes import wintypes
import numpy as np
from mss import mss

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# 线程局部 mss 实例，避免跨线程 GDI 冲突
_tls = threading.local()


def _get_mss():
    if not hasattr(_tls, 'mss'):
        _tls.mss = mss()
    return _tls.mss


def enum_visible_windows():
    windows = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title:
            windows.append((hwnd, title))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return windows


def get_window_rect(hwnd):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


# ============================================================
# 进程 / 窗口绑定（用于 Steam 创意工坊等场景）
# ============================================================

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def get_window_process_name(hwnd):
    """返回窗口所属进程的可执行文件名（小写），失败返回空串"""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ''
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return ''


def find_windows_by_process(names):
    """按进程名查找可见窗口，返回 [(hwnd, title)]"""
    wanted = {n.lower() for n in names}
    found = []
    for hwnd, title in enum_visible_windows():
        if get_window_process_name(hwnd) in wanted:
            found.append((hwnd, title))
    return found


STEAM_PROCESS_NAMES = ('steam.exe', 'steamwebhelper.exe')


def find_steam_window():
    """查找 Steam 主窗口，返回 (hwnd, title) 或 None。

    Steam 客户端的商店/创意工坊页面由 steamwebhelper 渲染，
    但顶层窗口通常属于 steam.exe，这里两者都匹配，并取面积最大的窗口。
    """
    best = None
    for hwnd, title in find_windows_by_process(STEAM_PROCESS_NAMES):
        x, y, w, h = get_window_rect(hwnd)
        if w < 300 or h < 200:
            continue
        area = w * h
        if best is None or area > best[0]:
            best = (area, hwnd, title)
    if best:
        return best[1], best[2]
    return None


def capture_fullscreen():
    sct = _get_mss()
    monitor = sct.monitors[1]
    shot = sct.grab(monitor)
    arr = np.frombuffer(shot.bgra, dtype=np.uint8)
    arr = arr.reshape(shot.height, shot.width, 4)
    rgb = arr[:, :, :3][:, :, ::-1]
    return rgb


def capture_region(x, y, w, h):
    sct = _get_mss()
    region = {'left': x, 'top': y, 'width': w, 'height': h}
    shot = sct.grab(region)
    arr = np.frombuffer(shot.bgra, dtype=np.uint8)
    arr = arr.reshape(shot.height, shot.width, 4)
    rgb = arr[:, :, :3][:, :, ::-1]
    return rgb


# ============================================================
# 窗口级截图：不依赖窗口是否在最前，也不会把覆盖层截进去
# ============================================================

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', wintypes.DWORD),
        ('biWidth', wintypes.LONG),
        ('biHeight', wintypes.LONG),
        ('biPlanes', wintypes.WORD),
        ('biBitCount', wintypes.WORD),
        ('biCompression', wintypes.DWORD),
        ('biSizeImage', wintypes.DWORD),
        ('biXPelsPerMeter', wintypes.LONG),
        ('biYPelsPerMeter', wintypes.LONG),
        ('biClrUsed', wintypes.DWORD),
        ('biClrImportant', wintypes.DWORD),
    ]


gdi32 = ctypes.windll.gdi32
_PW_RENDERFULLCONTENT = 0x00000002

# 64 位下必须声明句柄类型，否则 HDC/HBITMAP 会被截断成 32 位
user32.GetWindowDC.restype = wintypes.HDC
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                            wintypes.UINT, ctypes.c_void_p,
                            ctypes.POINTER(_BITMAPINFOHEADER), wintypes.UINT]


def capture_window(hwnd, client_only=False):
    """用 PrintWindow 直接抓取窗口内容（被遮挡也能抓）

    返回 RGB ndarray，失败返回 None。Steam 的 CEF 页面需要
    PW_RENDERFULLCONTENT，否则可能得到黑图。
    """
    rect = wintypes.RECT()
    if client_only:
        ok = user32.GetClientRect(hwnd, ctypes.byref(rect))
    else:
        ok = user32.GetWindowRect(hwnd, ctypes.byref(rect))
    if not ok:
        return None
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w <= 0 or h <= 0 or w > 10000 or h > 10000:
        return None

    hdc = user32.GetWindowDC(hwnd)
    if not hdc:
        return None
    mem_dc = gdi32.CreateCompatibleDC(hdc)
    if not mem_dc:
        user32.ReleaseDC(hwnd, hdc)
        return None
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    if not bmp:
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hdc)
        return None

    old = gdi32.SelectObject(mem_dc, bmp)
    try:
        if not user32.PrintWindow(hwnd, mem_dc, _PW_RENDERFULLCONTENT):
            # 老系统/部分窗口不支持，再试一次不带 flag 的调用
            user32.PrintWindow(hwnd, mem_dc, 0)

        bi = _BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.biWidth = w
        bi.biHeight = -h  # 负数表示自上而下
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = 0  # BI_RGB

        buf = ctypes.create_string_buffer(w * h * 4)
        got = gdi32.GetDIBits(mem_dc, bmp, 0, h, buf,
                              ctypes.byref(bi), 0)
        if got != h:
            return None
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
        rgb = arr[:, :, :3][:, :, ::-1].copy()
        # 全黑/全透明通常说明该窗口不支持 PrintWindow
        if rgb.size == 0 or int(rgb.mean()) == 0:
            return None
        return rgb
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hdc)


def is_window_foreground(hwnd):
    """窗口是否处于最前（含其子窗口在前的情况）"""
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    if fg == hwnd:
        return True
    # 前台可能是该窗口的子窗口/弹出窗口
    root = user32.GetAncestor(fg, 2)  # GA_ROOT
    return root == hwnd


def is_window_minimized(hwnd):
    return bool(user32.IsIconic(hwnd))



def frame_hash(img):
    """降采样灰度图，用于帧间比较"""
    h, w = img.shape[:2]
    sh, sw = max(1, h // 64), max(1, w // 64)
    small = img[::sh, ::sw, :3].mean(axis=2)
    return small[:64, :64].astype(np.uint8)


def frame_hash_distance(h1, h2):
    """计算两帧的平均像素差异（MAD），返回差异值"""
    if h1.shape != h2.shape:
        return 9999
    return int(np.abs(h1.astype(np.int16) - h2.astype(np.int16)).mean())


def make_click_through(widget):
    hwnd = int(widget.winId())
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)


_WDA_EXCLUDEFROMCAPTURE = 0x00000011


def exclude_from_capture(widget):
    """让覆盖层不出现在屏幕截图/录屏里（Win10 2004+）

    否则 DXGI 截屏会把我们自己的译文当成画面内容重新 OCR。
    """
    try:
        hwnd = int(widget.winId())
        return bool(user32.SetWindowDisplayAffinity(hwnd, _WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False
