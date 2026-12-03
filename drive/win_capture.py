# -*- coding: utf-8 -*-
"""
窗口定位 / 置顶 / Win32 截图模块（drive 层，纯 ctypes 调 user32/gdi32，无需 pywin32）

功能（与业务解耦，供 sub_function 复用）:
- find_window(keyword)       按标题关键字(默认"梦幻西游")枚举可见窗口，返回 (hwnd, title)
- bring_to_top(hwnd)         恢复最小化 + 置顶(HWND_TOPMOST) + 激活前台
- get_window_rect(hwnd)      取窗口矩形 (left, top, right, bottom)，屏幕物理像素
- get_client_rect(hwnd)      取客户区矩形(屏幕绝对坐标) —— 后续"绝对坐标移动"的基准
- client_to_screen(hwnd,x,y) 客户区内相对坐标 -> 屏幕绝对坐标（直接喂给键鼠设备）
- capture_window(hwnd)       Win32 截图: PrintWindow(含D3D) -> BitBlt(窗口DC) -> BitBlt(屏幕DC)
- capture_game(keyword)      一步到位: 找窗 -> 置顶 -> 截图 -> 存盘
- find_game_windows(keyword) 业务层专用: 返回 {id: (left,top,right,bottom)}，无需业务层再枚举窗口
- grab_region(box)           按 (left,top,right,bottom) 区域截图，返回 PIL.Image

坐标约定:
- 进程启动即设为 DPI-Aware(Per-Monitor V2)，所有坐标均为屏幕物理像素，
  与 GetWindowRect / 键鼠设备 move_to_screen 的屏幕像素完全一致；
- 绝对坐标换算: screen_x = client_origin[0] + 客户区相对x，screen_y 同理。

截图策略（兼容 DirectX 渲染的游戏窗口，梦幻西游 DX/兼容模式均覆盖）:
1. PrintWindow(PW_RENDERFULLCONTENT=2)：Win8.1+ 可抓取 D3D/硬件加速内容，首选；
2. BitBlt(窗口DC)：兼容 GDI 渲染的窗口（含标题栏/边框）；
3. BitBlt(屏幕DC 按矩形裁剪)：任何可见窗口兜底。
   每轮都会对结果做"纯色=空白"校验，自动回退；截图前重新取一次 rect，
   避免窗口在恢复/移动过程中坐标过期。

典型用法:
    from drive.win_capture import capture_game, find_window, client_to_screen
    img, info = capture_game("梦幻西游", save_path="console_log/shot.png")
    # info.rect / info.client_origin / info.size 可保存供后续识别与绝对移动
    sx, sy = client_to_screen(info.hwnd, 640, 360)   # 游戏内某点 -> 屏幕绝对坐标
"""

import ctypes
import os
import time
from ctypes import wintypes
from typing import List, NamedTuple, Optional, Tuple

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ── 按标题匹配窗口时，排除这些进程 ──────────────────────────────
# 踩过的坑：用户打开文件夹「D:\python_code\梦幻西游」、或在 PyCharm 里编辑
# 带「梦幻西游」路径的文件时，窗口标题同样含关键字，会被误判成游戏窗口。
# 这些进程绝不可能承载游戏画面，直接排除。
_NON_GAME_EXES = {
    "explorer.exe",                 # 文件资源管理器（最常见误匹配）
    "pycharm64.exe", "pycharm.exe", "idea64.exe", "devenv.exe",
    "code.exe", "sublime_text.exe", "notepad.exe", "notepad++.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "iexplore.exe",
    "cmd.exe", "powershell.exe", "windowsterminal.exe",
}


def _get_process_exe(hwnd) -> str:
    """取窗口所属进程的 exe 文件名（小写）；失败返回空串。"""
    try:
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = _kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            _kernel32.CloseHandle(h)
    except Exception:
        return ""

# ── DPI 感知：保证取坐标/截图/键鼠移动全在物理像素下 ──────────────
try:
    # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
    _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass

# ── 常用 Win32 常量 ──────────────────────────────────────────────
SW_RESTORE = 9
SW_SHOW = 5
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2
SRCCOPY = 0x00CC0020
BI_RGB = 0
VK_ALT = 0x12
KEYEVENTF_KEYUP = 0x0002

# ── ctypes 类型别名 ──────────────────────────────────────────────
HWND = wintypes.HWND
UINT = wintypes.UINT
LPARAM = wintypes.LPARAM
WPARAM = wintypes.WPARAM
DWORD = wintypes.DWORD
LONG = wintypes.LONG
BOOL = wintypes.BOOL
HDC = ctypes.c_void_p
HGDIOBJ = ctypes.c_void_p
LPVOID = ctypes.c_void_p

WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, HWND, LPARAM)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", DWORD * 3)]


# ── user32 签名 ──────────────────────────────────────────────────
_user32.EnumWindows.argtypes = [WNDENUMPROC, LPARAM]
_user32.EnumWindows.restype = BOOL
_user32.GetWindowTextLengthW.argtypes = [HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.IsWindowVisible.argtypes = [HWND]
_user32.IsWindowVisible.restype = BOOL
_user32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = LONG
_user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = BOOL
_user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetClientRect.restype = BOOL
_user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = BOOL
_user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
_user32.ShowWindow.restype = BOOL
_user32.IsIconic.argtypes = [HWND]
_user32.IsIconic.restype = BOOL
_user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, UINT]
_user32.SetWindowPos.restype = BOOL
_user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, DWORD, ctypes.c_ulong]
_user32.SetForegroundWindow.argtypes = [HWND]
_user32.SetForegroundWindow.restype = BOOL
_user32.BringWindowToTop.argtypes = [HWND]
_user32.BringWindowToTop.restype = BOOL
_user32.GetDC.argtypes = [HWND]
_user32.GetDC.restype = HDC
_user32.GetWindowDC.argtypes = [HWND]
_user32.GetWindowDC.restype = HDC
_user32.ReleaseDC.argtypes = [HWND, HDC]
_user32.ReleaseDC.restype = ctypes.c_int
_user32.PrintWindow.argtypes = [HWND, HDC, UINT]
_user32.PrintWindow.restype = BOOL

# ── gdi32 签名 ───────────────────────────────────────────────────
_gdi32.CreateCompatibleDC.argtypes = [HDC]
_gdi32.CreateCompatibleDC.restype = HDC
_gdi32.CreateCompatibleBitmap.argtypes = [HDC, ctypes.c_int, ctypes.c_int]
_gdi32.CreateCompatibleBitmap.restype = LPVOID
_gdi32.SelectObject.argtypes = [HDC, LPVOID]
_gdi32.SelectObject.restype = HGDIOBJ
_gdi32.BitBlt.argtypes = [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          HDC, ctypes.c_int, ctypes.c_int, DWORD]
_gdi32.BitBlt.restype = BOOL
_gdi32.DeleteObject.argtypes = [LPVOID]
_gdi32.DeleteObject.restype = BOOL
_gdi32.DeleteDC.argtypes = [HDC]
_gdi32.DeleteDC.restype = BOOL
_gdi32.GetDIBits.argtypes = [HDC, LPVOID, UINT, UINT, LPVOID,
                             ctypes.POINTER(BITMAPINFO), UINT]
_gdi32.GetDIBits.restype = ctypes.c_int


class WindowInfo(NamedTuple):
    """窗口信息快照（截图/坐标移动共用）"""
    hwnd: int
    title: str
    rect: Tuple[int, int, int, int]        # 窗口矩形 (left, top, right, bottom) 屏幕物理像素
    client_origin: Tuple[int, int]         # 客户区左上角在屏幕上的绝对坐标 (x, y)
    size: Tuple[int, int]                  # 窗口像素尺寸 (width, height)


# ── 窗口查找 ─────────────────────────────────────────────────────
def _get_title(hwnd):
    """取窗口标题(UTF-16 -> str)。"""
    n = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _enum_windows():
    """枚举全部顶层窗口 hwnd 列表。"""
    hwnds = []

    @WNDENUMPROC
    def _cb(hwnd, lparam):
        hwnds.append(hwnd)
        return True

    _user32.EnumWindows(_cb, 0)
    return hwnds


def find_windows(keyword="梦幻西游", exclude_exes=None) -> List[Tuple[int, str]]:
    """按标题关键字查找所有可见顶层窗口，返回 [(hwnd, title), ...]。

    过滤规则：必须可见、标题非空且包含 keyword、不是纯工具窗(TOOLWINDOW)，
    并且**排除资源管理器 / 编辑器 / 浏览器等不可能承载游戏的进程**。

    为什么要按进程排除：标题匹配是模糊的，用户打开「D:/python_code/梦幻西游」
    文件夹或用 PyCharm 编辑该目录下的文件时，窗口标题同样含关键字，
    会被误判成游戏窗口（实测踩到，导致截图截到资源管理器、鼠标模型识别不到光标）。

    :param keyword:     标题关键字
    :param exclude_exes: 额外要排除的进程名（小写 exe），会与内置黑名单合并；
                         传空集合 set() 可关闭内置黑名单（不推荐）
    """
    excluded = set(_NON_GAME_EXES)
    if exclude_exes is not None:
        excluded |= {e.lower() for e in exclude_exes}

    results = []
    for hwnd in _enum_windows():
        if not _user32.IsWindowVisible(hwnd):
            continue
        title = _get_title(hwnd)
        if not title or keyword not in title:
            continue
        exstyle = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if (exstyle & WS_EX_TOOLWINDOW) and not (exstyle & WS_EX_APPWINDOW):
            continue
        if _get_process_exe(hwnd) in excluded:
            continue
        results.append((hwnd, title))
    return results


def find_window(keyword="梦幻西游", index=0) -> Tuple[int, str]:
    """取第 index 个匹配窗口 (hwnd, title)；找不到抛 LookupError。"""
    wins = find_windows(keyword)
    if index >= len(wins):
        raise LookupError(
            f"未找到标题包含 '{keyword}' 的可见窗口（当前匹配 {len(wins)} 个）")
    return wins[index]


# ── 坐标 ─────────────────────────────────────────────────────────
def get_window_rect(hwnd) -> Tuple[int, int, int, int]:
    """窗口矩形 (left, top, right, bottom)，屏幕物理像素。"""
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def get_client_rect(hwnd) -> Tuple[int, int, int, int]:
    """客户区矩形（屏幕绝对坐标），即游戏画面实际区域。

    client_origin = (left, top) 是后续"绝对坐标移动"的基准点:
        屏幕绝对坐标 = client_origin + 客户区内的相对偏移
    """
    r = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + r.right, pt.y + r.bottom)


def client_to_screen(hwnd, x, y) -> Tuple[int, int]:
    """客户区内相对坐标 -> 屏幕绝对坐标（可直接用于键鼠设备 move_to_screen）。"""
    pt = wintypes.POINT(int(x), int(y))
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y)


def get_window_info(hwnd) -> WindowInfo:
    """汇总窗口信息快照。"""
    rect = get_window_rect(hwnd)
    cli = get_client_rect(hwnd)
    return WindowInfo(
        hwnd=hwnd,
        title=_get_title(hwnd),
        rect=rect,
        client_origin=(cli[0], cli[1]),
        size=(rect[2] - rect[0], rect[3] - rect[1]),
    )


# ── 置顶 / 前台 ──────────────────────────────────────────────────
def set_topmost(hwnd, on=True, wait=0.0):
    """设置/取消窗口置顶（不移动、不改变大小）。on=True 时窗口保持在最上层。"""
    _user32.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST,
                         0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    if wait:
        time.sleep(wait)


def bring_to_top(hwnd, wait=0.4) -> WindowInfo:
    """把窗口带到最上层并激活为前台（截图/操作前调用）。

    步骤：最小化则还原 -> 显示 -> 置顶 -> 激活前台(Alt 键技巧绕过前台锁)
          -> 等待窗口完成绘制；返回最新窗口信息。
    """
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.15)
    _user32.ShowWindow(hwnd, SW_SHOW)
    set_topmost(hwnd, on=True)
    # Windows 前台锁绕过：模拟按一下 Alt 再 SetForegroundWindow
    _user32.keybd_event(VK_ALT, 0, 0, 0)
    _user32.keybd_event(VK_ALT, 0, KEYEVENTF_KEYUP, 0)
    _user32.SetForegroundWindow(hwnd)
    _user32.BringWindowToTop(hwnd)
    time.sleep(wait)
    return get_window_info(hwnd)


# ── Win32 截图 ───────────────────────────────────────────────────
def _is_blank(img) -> bool:
    """纯色(灰度极差 < 10)视为空白，用于识别截图是否失败。"""
    try:
        mn, mx = img.convert("L").getextrema()
        return mx - mn < 10
    except Exception:
        return False


def _dib_to_image(hdc, bmp, w, h):
    """把 HBITMAP 用 GetDIBits 取像素并转 PIL Image(BGRX32 -> RGB)。"""
    from PIL import Image

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h          # 负数 = 自上而下(BGRX)
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bmi.bmiHeader.biSizeImage = w * h * 4
    buf = ctypes.create_string_buffer(w * h * 4)
    lines = _gdi32.GetDIBits(hdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    if lines != h:
        return None
    img = Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
    return img.copy()


def _capture_impl(hwnd, rect, w, h, method):
    """单种方式截图；失败/异常返回 None。method: printwindow | window | screen"""
    hdc_screen = _user32.GetDC(None)
    hmem = _gdi32.CreateCompatibleDC(hdc_screen)
    bmp = _gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    if not hmem or not bmp:
        if hmem:
            _gdi32.DeleteDC(hmem)
        if bmp:
            _gdi32.DeleteObject(bmp)
        _user32.ReleaseDC(None, hdc_screen)
        return None
    old = _gdi32.SelectObject(hmem, bmp)
    img = None
    try:
        if method == "printwindow":
            ok = bool(_user32.PrintWindow(hwnd, hmem, PW_RENDERFULLCONTENT))
        elif method == "window":
            hdc_win = _user32.GetWindowDC(hwnd)
            try:
                ok = bool(_gdi32.BitBlt(hmem, 0, 0, w, h, hdc_win, 0, 0, SRCCOPY))
            finally:
                _user32.ReleaseDC(hwnd, hdc_win)
        else:  # screen：屏幕 DC 按窗口矩形裁剪
            ok = bool(_gdi32.BitBlt(hmem, 0, 0, w, h, hdc_screen,
                                    rect[0], rect[1], SRCCOPY))
        if ok:
            img = _dib_to_image(hmem, bmp, w, h)
    finally:
        _gdi32.SelectObject(hmem, old)
        _gdi32.DeleteObject(bmp)
        _gdi32.DeleteDC(hmem)
        _user32.ReleaseDC(None, hdc_screen)
    return img


def capture_window(hwnd, rect=None, wait=0.35):
    """Win32 截图，返回 (PIL.Image, rect)。

    :param hwnd: 目标窗口句柄
    :param rect: 可传入先前保存的窗口矩形复用（不传则每次重新获取）
    :param wait: 截图失败(空白)后的重试间隔
    :return: (image, rect)，rect 为本次实际截图对应的窗口矩形(屏幕物理像素)
    """
    if rect is None:
        rect = get_window_rect(hwnd)
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    if w <= 0 or h <= 0:
        raise ValueError(f"窗口矩形无效: {rect}")

    img = None
    for _ in range(2):                     # 重试一轮，避免窗口绘制中导致空白
        rect = get_window_rect(hwnd)       # 每轮重新取，窗口可能在恢复/移动中
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if w <= 0 or h <= 0:
            break
        for method in ("printwindow", "window", "screen"):
            img = _capture_impl(hwnd, rect, w, h, method)
            if img is not None and not _is_blank(img):
                return img, rect
        time.sleep(wait)
    # 全部失败：返回最后一次结果（可能为 None 或空白图），交由调用方判断
    return img, rect


def capture_game(keyword="梦幻西游", save_path=None, wait=0.4, index=0):
    """一步到位：找窗 -> 置顶 -> 截图 -> 存盘。

    :return: (PIL.Image, WindowInfo)
    """
    hwnd, title = find_window(keyword, index=index)
    info = bring_to_top(hwnd, wait=wait)
    img, rect = capture_window(hwnd)
    if save_path:
        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
        img.save(save_path)
    return img, info


# ── 多窗口查找（业务层专用：仅返回 {id: box}，无需业务层再枚举窗口） ──
# 缓存最近一次 find_game_windows 的 id->hwnd 映射，供截图/置顶反查使用
_game_windows_cache = {}


def find_game_windows(keyword="梦幻西游", exclude_exes=None):
    """查找所有标题含 keyword 的可见窗口，返回 {id: box}。

    业务层（sub_function）统一用此函数拿窗口，不再自行调用 find_window/EnumWindows。
    会自动排除资源管理器 / 编辑器 / 浏览器等同名误匹配窗口（见 find_windows）。

    :param keyword: 窗口标题关键字，默认 "梦幻西游"
    :param exclude_exes: 额外排除的进程名（小写 exe）
    :return: dict，key 为从 0 递增的整数 id，value 为窗口矩形
             box = (left, top, right, bottom)，均为屏幕物理像素，
             可直接喂给 grab_region(box) 裁剪截图，或 ImageGrab.grab(box)。
    """
    global _game_windows_cache
    _game_windows_cache = {}
    result = {}
    for idx, (hwnd, title) in enumerate(find_windows(keyword, exclude_exes=exclude_exes)):
        rect = get_window_rect(hwnd)
        result[idx] = rect
        _game_windows_cache[idx] = hwnd
    return result


def get_hwnd_by_id(wid):
    """按 id 反查窗口 hwnd（find_game_windows 缓存）。找不到返回 None。"""
    return _game_windows_cache.get(wid)


def grab_region(box, save_path=None):
    """按 box=(left, top, right, bottom) 裁剪屏幕区域截图，返回 PIL.Image(RGB)。

    直接对屏幕物理像素区域做截图，兼容 DirectX 游戏窗口（依赖 DPI-Aware，
    见模块顶部 SetProcessDpiAwarenessContext）。box 来自 find_game_windows 的返回值。
    """
    from PIL import ImageGrab

    img = ImageGrab.grab((box[0], box[1], box[2], box[3]))
    if save_path:
        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
        img.save(save_path)
    return img


# ── 自测 ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    kw = sys.argv[1] if len(sys.argv) > 1 else "梦幻西游"
    wins = find_windows(kw)
    print(f"匹配到 {len(wins)} 个窗口:")
    for h, t in wins:
        print(f"  hwnd=0x{h:X}  title={t!r}")
    if not wins:
        sys.exit("未找到窗口")
    hwnd, title = wins[0]
    info = bring_to_top(hwnd)
    print("窗口信息:", info)
    img, rect = capture_window(hwnd)
    if img is None or _is_blank(img):
        print("截图失败/内容空白")
    else:
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           "console_log", "win_capture_selfcheck.png")
        img.save(out)
        print(f"截图OK: {os.path.abspath(out)}  size={img.size}  rect={rect}")
