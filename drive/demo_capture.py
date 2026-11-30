# -*- coding: utf-8 -*-
"""
验证 win_capture：找【梦幻西游】窗口 -> 置顶/前台 -> 取坐标 -> Win32 截图存盘。

输出:
- 匹配到的窗口列表
- 置顶后的窗口信息: rect / client_origin / size（坐标保留，供后续绝对坐标移动）
- 客户区内某点换算成屏幕绝对坐标的示例
- 截图文件路径、尺寸与校验结果
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drive.win_capture import (
    find_windows, find_window, bring_to_top,
    client_to_screen, capture_window, get_client_rect,
)


def main():
    print("[1] 查找标题包含「梦幻西游」的可见窗口 ...")
    wins = find_windows("梦幻西游")
    print(f"    匹配到 {len(wins)} 个窗口:")
    for h, t in wins:
        print(f"      hwnd=0x{h:X}  title={t!r}")
    if not wins:
        print("    ✗ 未找到窗口，请确认游戏已打开")
        return 1

    hwnd, title = wins[0]
    print(f"\n[2] 使用窗口: hwnd=0x{hwnd:X}  title={title!r}")
    print("    置顶 + 激活前台 ...")
    info = bring_to_top(hwnd)
    print(f"    窗口矩形 rect        = {info.rect}")
    print(f"    客户区原点 client_origin = {info.client_origin}   ← 绝对坐标移动基准")
    print(f"    窗口尺寸 size        = {info.size}")

    cli = get_client_rect(hwnd)
    print(f"    客户区矩形(屏幕绝对) = {cli}")

    print("\n[3] 客户区内相对坐标 -> 屏幕绝对坐标 示例:")
    for rel in ((100, 100), (640, 360)):
        sx, sy = client_to_screen(hwnd, rel[0], rel[1])
        print(f"      相对({rel[0]}, {rel[1]}) -> 屏幕绝对({sx}, {sy})  (可直接 move_to_screen)")

    print("\n[4] Win32 截图 (PrintWindow/BitBlt) ...")
    img, rect = capture_window(hwnd)
    if img is None:
        print("    ✗ 截图失败")
        return 1
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "..", "console_log", "window_capture_test.png")
    img.save(out)
    gray = img.convert("L")
    mn, mx = gray.getextrema()
    blank = "空白" if mx - mn < 10 else "正常"
    print(f"    ✓ 截图成功: {os.path.abspath(out)}")
    print(f"      尺寸={img.size}  截图区域rect={rect}  内容校验={blank} "
          f"(灰度范围 {mn}-{mx})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
