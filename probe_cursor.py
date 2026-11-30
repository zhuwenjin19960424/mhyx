# -*- coding: utf-8 -*-
"""probe_cursor.py —— 诊断：截图里能否识别到游戏光标、用什么置信度。"""
import sys
import time
import cv2
import numpy as np

import sub_function.tool as tool
from drive.win_capture import find_game_windows, get_hwnd_by_id, bring_to_top
from drive import get_device
from drive.infer_yolo import predict


def main():
    wins = find_game_windows()
    print("匹配窗口:", wins)
    wid = max(wins, key=lambda k: (wins[k][2]-wins[k][0])*(wins[k][3]-wins[k][1]))
    box = wins[wid]
    left, top, right, bottom = box
    print(f"用窗口 id={wid} box={box}")

    hwnd = get_hwnd_by_id(wid)
    if hwnd:
        bring_to_top(hwnd, wait=0.3)

    dev = get_device()
    if dev is None:
        print("设备不可用")
        return 1

    # 把系统光标移到窗口中心（屏幕坐标）
    cx_screen = (left + right) // 2
    cy_screen = (top + bottom) // 2
    print(f"移动系统光标到屏幕中心 ({cx_screen},{cy_screen}) ...")
    dev.move_to_screen(cx_screen, cy_screen)
    # 等游戏在该位置渲染自己的光标（梦幻西游是游戏内绘制光标）
    time.sleep(0.8)
    print(f"  实际光标位置: {dev.get_position()}")

    img = tool.screenshot(box, save_path="console_log/probe_full.png")
    rgb = np.array(img)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    tmp = "console_log/_probe_input.png"
    cv2.imwrite(tmp, bgr)

    for conf in (0.3, 0.4, 0.5, 0.6):
        dets = predict(tmp, tool.MOUSE_MODEL, conf=conf)
        print(f"\n[conf={conf}] 原始扁平结果: {dets}")
        # 解析中心点
        pts = []
        for i in range(0, len(dets)-1, 2):
            p = dets[i+1]
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                pts.append((int(round(p[0])), int(round(p[1]))))
        print(f"  解析到的光标点: {pts}")
        # 画出来
        for (x, y) in pts:
            cv2.circle(bgr, (x, y), 12, (0, 0, 255), 3)
    cv2.imwrite("console_log/probe_marked.png", bgr)
    print("\n已保存: console_log/probe_full.png / probe_marked.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
