# -*- coding: utf-8 -*-
"""
tool/screenshot_loop.py —— 定时截图小工具

每隔 interval 秒对梦幻西游窗口截一张图，保存到 console_log/ 下。
用于持续观察游戏画面 / 收集训练数据（如 YOLO 标注素材）。

用法:
    D:/python/python.exe tool/screenshot_loop.py                  # 默认每 10s 一张
    D:/python/python.exe tool/screenshot_loop.py --interval 5     # 每 5s 一张
    D:/python/python.exe tool/screenshot_loop.py --max 100        # 截满 100 张自动退出(0=无限)
    D:/python/python.exe tool/screenshot_loop.py --keyword 梦幻西游
    D:/python/python.exe tool/screenshot_loop.py --prefix game    # 文件名前缀(默认 shot)

说明: 纯后台截图，不置顶、不抢焦点、不移动鼠标（PrintWindow 可直接截取后台窗口）。

运行期间 Ctrl+C 可随时安全停止。

保存位置: <项目根>/console_log/shot_YYYYMMDD_HHMMSS.png
"""

import argparse
import datetime
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):          # 管道里中文不乱码
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

# 项目根目录 = tool/ 的上一级
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from drive.win_capture import find_window, capture_window

_DEFAULT_SAVE_DIR = os.path.join(_ROOT, "console_log")


def parse_args():
    p = argparse.ArgumentParser(description="定时对梦幻西游窗口后台截图")
    p.add_argument("--interval", type=float, default=10.0, help="间隔秒数(默认10)")
    p.add_argument("--keyword", default="梦幻西游", help="窗口标题关键字(默认 梦幻西游)")
    p.add_argument("--max", type=int, default=0, help="最多截多少张, 0=无限(默认)")
    p.add_argument("--prefix", default="shot", help="文件名前缀(默认 shot)")
    p.add_argument("--outdir", default=_DEFAULT_SAVE_DIR, help="保存目录(默认 console_log)")
    return p.parse_args()


def main():
    args = parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    print(f"[截图循环] 查找窗口: {args.keyword}")
    try:
        hwnd, title = find_window(args.keyword)
    except LookupError as e:
        print(f"  ✗ {e}")
        return 1
    print(f"  ✓ hwnd=0x{hwnd:X}  title={title!r}")

    print(f"  保存目录: {os.path.abspath(args.outdir)}")
    print(f"  间隔 {args.interval}s，{'无限张' if args.max <= 0 else f'最多 {args.max} 张'}"
          f"，纯后台截图不置顶，Ctrl+C 停止\n")

    count = 0
    try:
        while True:
            t0 = time.time()
            try:
                img, rect = capture_window(hwnd)
            except Exception as e:
                print(f"  [{ts()}] 截图异常: {type(e).__name__}: {e}")
                time.sleep(args.interval)
                continue

            if img is None:
                print(f"  [{ts()}] 截图失败(窗口可能已关闭/不可见)")
                time.sleep(args.interval)
                continue

            fname = f"{args.prefix}_{datetime.datetime.now():%Y%m%d_%H%M%S}.png"
            path = os.path.join(args.outdir, fname)
            img.save(path)
            count += 1
            print(f"  [{ts()}] 已保存 #{count}: {path}  尺寸={img.size}  rect={rect}")

            if args.max > 0 and count >= args.max:
                print(f"\n已达上限 {args.max} 张，自动退出")
                break

            # 扣除截图耗时，保证两次截图间隔≈interval
            elapsed = time.time() - t0
            time.sleep(max(0.0, args.interval - elapsed))
    except KeyboardInterrupt:
        print(f"\n已手动停止，共保存 {count} 张截图")
    return 0


def ts():
    return datetime.datetime.now().strftime("%H:%M:%S")


if __name__ == "__main__":
    sys.exit(main())
