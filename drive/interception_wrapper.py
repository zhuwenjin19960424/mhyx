# -*- coding: utf-8 -*-
"""
Interception 鼠标/键盘操控模块
驱动文件 interception.dll 与本文件同目录，按 __file__ 自动定位。
"""

import ctypes
import os
import random
from ctypes import c_int, c_void_p, c_ushort, c_uint, c_short, c_long, byref, POINTER, Structure
import time

# ── 加载 DLL ─────────────────────────────────────────────────────
# 与 interception_wrapper.py 同目录的 interception.dll
_DLL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "interception.dll")
_dll = ctypes.WinDLL(_DLL_PATH)
_user32 = ctypes.WinDLL("user32.dll")

# ── 结构体 ───────────────────────────────────────────────────────
class KeyStroke(ctypes.Structure):
    _fields_ = [("code", c_ushort), ("state", c_ushort), ("information", c_uint)]

class MouseStroke(ctypes.Structure):
    _fields_ = [("state", c_ushort), ("flags", c_ushort), ("rolling", c_short),
                ("x", c_int), ("y", c_int), ("information", c_uint)]

class Stroke(ctypes.Union):
    _fields_ = [("key", KeyStroke), ("mouse", MouseStroke)]

class POINT(Structure):
    _fields_ = [("x", c_long), ("y", c_long)]

# ── Win32 API: GetCursorPos ──────────────────────────────────────
_user32.GetCursorPos.argtypes = [POINTER(POINT)]
_user32.GetCursorPos.restype = c_int
_user32.GetSystemMetrics.argtypes = [c_int]
_user32.GetSystemMetrics.restype = c_int

SM_CXSCREEN = 0
SM_CYSCREEN = 1

# ── Interception 函数签名 ────────────────────────────────────────
_dll.interception_create_context.restype  = c_void_p
_dll.interception_destroy_context.restype = c_int
_dll.interception_destroy_context.argtypes = [c_void_p]
_dll.interception_is_keyboard.restype = c_int
_dll.interception_is_keyboard.argtypes = [c_int]
_dll.interception_send.restype  = c_int
_dll.interception_send.argtypes = [c_void_p, c_int, c_void_p, c_uint]

# ── 鼠标常量 ─────────────────────────────────────────────────────
MOUSE_STATE_LEFT   = 0x0001
MOUSE_STATE_RIGHT  = 0x0002
MOUSE_STATE_MIDDLE = 0x0004

MOUSE_LEFT_DOWN   = 0x0001
MOUSE_LEFT_UP     = 0x0002
MOUSE_RIGHT_DOWN  = 0x0004
MOUSE_RIGHT_UP    = 0x0008
MOUSE_MIDDLE_DOWN = 0x0010
MOUSE_MIDDLE_UP   = 0x0020
MOUSE_WHEEL       = 0x0400
MOUSE_MOVE_ABSOLUTE = 0x8000
MOUSE_MOVE_RELATIVE = 0x0000

# ── 常用扫描码 ───────────────────────────────────────────────────
SCANCODE = {
    "ESC": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06,
    "6": 0x07, "7": 0x08, "8": 0x09, "9": 0x0A, "0": 0x0B,
    "-": 0x0C, "=": 0x0D, "BACKSPACE": 0x0E, "TAB": 0x0F,
    "Q": 0x10, "W": 0x11, "E": 0x12, "R": 0x13, "T": 0x14,
    "Y": 0x15, "U": 0x16, "I": 0x17, "O": 0x18, "P": 0x19,
    "[": 0x1A, "]": 0x1B, "ENTER": 0x1C, "CTRL": 0x1D,
    "A": 0x1E, "S": 0x1F, "D": 0x20, "F": 0x21, "G": 0x22,
    "H": 0x23, "J": 0x24, "K": 0x25, "L": 0x26,
    ";": 0x27, "'": 0x28, "`": 0x29,
    "SHIFT": 0x2A, "\\": 0x2B,
    "Z": 0x2C, "X": 0x2D, "C": 0x2E, "V": 0x2F,
    "B": 0x30, "N": 0x31, "M": 0x32,
    ",": 0x33, ".": 0x34, "/": 0x35,
    "ALT": 0x38, "SPACE": 0x39, "CAPS": 0x3A,
    "F1": 0x3B, "F2": 0x3C, "F3": 0x3D, "F4": 0x3E,
    "F5": 0x3F, "F6": 0x40, "F7": 0x41, "F8": 0x42,
    "F9": 0x43, "F10": 0x44, "F11": 0x57, "F12": 0x58,
    "UP": 0x48, "DOWN": 0x50, "LEFT": 0x4B, "RIGHT": 0x4D,
}


class Device:
    """Interception 操控器"""

    def __init__(self):
        self.ctx = _dll.interception_create_context()
        if not self.ctx:
            raise RuntimeError("创建上下文失败，请确认 Interception 驱动已安装")

        self.kb_id = None
        self.mouse_id = None
        for i in range(1, 21):
            try:
                if _dll.interception_is_keyboard(i):
                    if self.kb_id is None:
                        self.kb_id = i
                else:
                    if self.mouse_id is None:
                        self.mouse_id = i
            except:
                continue
            if self.kb_id is not None and self.mouse_id is not None:
                break

        if self.kb_id is None:
            raise RuntimeError("未找到键盘设备")
        if self.mouse_id is None:
            raise RuntimeError("未找到鼠标设备")

        # 缓存屏幕尺寸
        self._screen_w = _user32.GetSystemMetrics(SM_CXSCREEN)
        self._screen_h = _user32.GetSystemMetrics(SM_CYSCREEN)

        print(f"已就绪: 键盘={self.kb_id}, 鼠标={self.mouse_id}, 屏幕={self._screen_w}x{self._screen_h}")

    def close(self):
        if self.ctx:
            _dll.interception_destroy_context(self.ctx)
            self.ctx = None

    # ═══════════════════════════════════════════════════════════════
    #  鼠标 —— 位置获取
    # ═══════════════════════════════════════════════════════════════
    def get_position(self):
        """
        获取当前鼠标位置
        返回: (screen_x, screen_y) 屏幕像素坐标
        """
        pt = POINT()
        _user32.GetCursorPos(byref(pt))
        return (pt.x, pt.y)

    def screen_to_interception(self, screen_x, screen_y):
        """
        屏幕像素坐标 -> Interception 绝对坐标 (0-65535)
        注: 本机实测 interception.dll 仅支持相对移动(见 move_to 说明)，此换算
            保留仅用于记录/其它驱动版本；move_to_screen 已改为 SetCursorPos 精确绝对移动。
        """
        ix = int(screen_x * 65535 / self._screen_w)
        iy = int(screen_y * 65535 / self._screen_h)
        return (ix, iy)

    def interception_to_screen(self, ix, iy):
        """
        Interception 绝对坐标 -> 屏幕像素坐标
        """
        sx = int(ix * self._screen_w / 65535)
        sy = int(iy * self._screen_h / 65535)
        return (sx, sy)

    # ═══════════════════════════════════════════════════════════════
    #  鼠标 —— 移动 / 点击
    # ═══════════════════════════════════════════════════════════════
    def _send_mouse(self, flags, state=0, rolling=0, x=0, y=0):
        stroke = Stroke()
        stroke.mouse.flags   = flags
        stroke.mouse.state   = state
        stroke.mouse.rolling = rolling
        stroke.mouse.x = x
        stroke.mouse.y = y
        _dll.interception_send(self.ctx, self.mouse_id, byref(stroke), 1)

    def move_to(self, x, y):
        """
        相对移动（实测本机 interception.dll 实际语义：增量移动，坐标带 ~0.625 固定缩放；
        0x8000 绝对标志/0-65535 归一化均无效，绝对定位请用 move_to_screen）。
        """
        self._send_mouse(MOUSE_MOVE_RELATIVE, x=x, y=y)

    def move_to_screen(self, screen_x, screen_y, tol=8, max_iter=12, scale=0.625):
        """
        绝对移动（闭环精确）：interception 相对增量 + GetCursorPos 反馈逐步逼近。

        实测结论（本机 interception.dll，2560x1440）:
        - 驱动只有"相对移动"语义：flags 0x8000/0x800/0x0 行为相同，增量带 ~0.625 固定缩放；
        - 梦幻西游窗口激活后会锁定 user32.SetCursorPos（API 级定位失效），
          但 interception 驱动级相对注入仍有效，故用相对增量补偿缩放逐次逼近；
        - 一般 1~2 次迭代即可到位（容差 tol 像素）。
        """
        tx, ty = int(screen_x), int(screen_y)
        for _ in range(max_iter):
            cx, cy = self.get_position()
            dx, dy = tx - cx, ty - cy
            if abs(dx) <= tol and abs(dy) <= tol:
                return
            self.move_relative(int(round(dx / scale)), int(round(dy / scale)))
            time.sleep(0.12)

    def move_relative(self, dx, dy):
        """相对移动（原始接口：发给驱动的增量即 (dx, dy)，不做缩放补偿）。"""
        self._send_mouse(MOUSE_MOVE_RELATIVE, x=dx, y=dy)

    def relative_move(self, dx, dy, scale=0.625):
        """相对移动（带缩放补偿）：实际发给驱动的增量 = round((dx, dy) / scale)。

        实测本机 interception.dll 对相对增量带 ~0.625 固定缩放，直接发 (dx,dy)
        光标只会移动 dx*0.625 像素。除以 scale 后光标才能精确移动 dx 像素。
        move_to_screen 的闭环也基于本函数。当换机器 / 换 DPI / 换 interception.dll
        版本导致缩放变化时，只需调整 scale 参数即可。
        """
        self._send_mouse(MOUSE_MOVE_RELATIVE,
                         x=int(round(dx / scale)), y=int(round(dy / scale)))

    def click(self, button="left"):
        """
        鼠标点击一次（左/右/中键）。

        按下时长取 40~90ms 随机值，模拟真人按键节奏（真人点击落在 50~120ms）。

        官方 interception 语义: 按键事件写在 stroke.state(0x001 按下/0x002 抬起)，
        stroke.flags 是移动标志(0)。旧实现把 down/up 常量错放进 flags 且抬起时
        state=0，导致按键事件丢失(实测 GetAsyncKeyState 无反应)，已修正。
        """
        btns = {
            "left":   (MOUSE_LEFT_DOWN,   MOUSE_LEFT_UP),
            "right":  (MOUSE_RIGHT_DOWN,  MOUSE_RIGHT_UP),
            "middle": (MOUSE_MIDDLE_DOWN, MOUSE_MIDDLE_UP),
        }
        down_state, up_state = btns.get(button, btns["left"])
        self._send_mouse(MOUSE_MOVE_RELATIVE, state=down_state)
        time.sleep(random.uniform(0.04, 0.09))
        self._send_mouse(MOUSE_MOVE_RELATIVE, state=up_state)

    def double_click(self, button="left"):
        self.click(button)
        time.sleep(0.05)
        self.click(button)

    def scroll(self, amount):
        """滚轮: 正=上, 负=下（state=MOUSE_WHEEL, rolling 为格数*120）"""
        self._send_mouse(MOUSE_MOVE_RELATIVE, state=MOUSE_WHEEL,
                         rolling=int(amount) * 120)

    # ═══════════════════════════════════════════════════════════════
    #  键盘
    # ═══════════════════════════════════════════════════════════════
    def key_press(self, key, hold=0.05):
        keys = key if isinstance(key, list) else [key]
        for k in keys:
            code = SCANCODE.get(k.upper(), k) if isinstance(k, str) else k
            stroke = Stroke()
            stroke.key.code = code
            stroke.key.state = 0
            _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)
        time.sleep(hold)
        for k in reversed(keys):
            code = SCANCODE.get(k.upper(), k) if isinstance(k, str) else k
            stroke = Stroke()
            stroke.key.code = code
            stroke.key.state = 1
            _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)

    def key_down(self, key):
        code = SCANCODE.get(key.upper(), key) if isinstance(key, str) else key
        stroke = Stroke()
        stroke.key.code = code
        stroke.key.state = 0
        _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)

    def key_up(self, key):
        code = SCANCODE.get(key.upper(), key) if isinstance(key, str) else key
        stroke = Stroke()
        stroke.key.code = code
        stroke.key.state = 1
        _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)

    def type_text(self, text, interval=0.02):
        for ch in text:
            if ch == " ":
                self.key_press("SPACE", hold=interval)
            elif ch == "\n":
                self.key_press("ENTER", hold=interval)
            else:
                self.key_press(ch.upper(), hold=interval)

    def key_combo(self, *keys, hold=0.05):
        """键盘组合键：全部按下 -> 全部抬起（如 ALT+G、CTRL+SHIFT+A）。

        与 key_press（逐键 按下+抬起）不同，本函数先同时按下所有键、停顿 hold 秒、
        再同时抬起，形成真正的"组合"效果。参数可为字符串或扫描码(int)：
            dev.key_combo("ALT", "G")          # 等价旧代码的 keyboard_combination("ALT","G")
            dev.key_combo("CTRL", "SHIFT", "A")
        """
        codes = []
        for k in keys:
            code = SCANCODE.get(k.upper(), k) if isinstance(k, str) else k
            codes.append(code)
        for c in codes:
            stroke = Stroke()
            stroke.key.code = c
            stroke.key.state = 0              # 0 = 按下(make)
            _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)
        time.sleep(hold)
        for c in codes:
            stroke = Stroke()
            stroke.key.code = c
            stroke.key.state = 1              # 1 = 抬起(break)
            _dll.interception_send(self.ctx, self.kb_id, byref(stroke), 1)


# ═══════════════════════════════════════════════════════════════════
#  单例：整个进程只创建一个 Device，避免每个任务重复初始化驱动
# ═══════════════════════════════════════════════════════════════════
_device = None
_device_failed = False


def get_device():
    """获取(懒加载)进程唯一的 Device 实例；创建失败仅记录一次并返回 None。"""
    global _device, _device_failed
    if _device is not None:
        return _device
    if _device_failed:
        return None
    try:
        _device = Device()
    except Exception as e:
        _device_failed = True
        print(f"[interception] 设备不可用，已跳过: {e}")
    return _device


def release_device():
    """释放设备并复位失败标志（程序退出时调用）。"""
    global _device, _device_failed
    if _device is not None:
        try:
            _device.close()
        except Exception:
            pass
        _device = None
    _device_failed = False


# ═══════════════════════════════════════════════════════════════════
#  示例
# ═══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    dev = Device()

    # 获取当前鼠标位置
    pos = dev.get_position()
    print(f"当前鼠标位置: 屏幕({pos[0]}, {pos[1]})")

    dev.move_to_screen(pos[0]+100,pos[1]-100)

    dev.close()
