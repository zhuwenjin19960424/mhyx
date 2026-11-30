# -*- coding: utf-8 -*-
"""
测试脚本：截图确认对话窗口 + OCR 坐标 Y-10 闭环移动

用法：
    D:/python/python.exe test_ocr_move.py [目标文字] [--wid N]

步骤：
  [1] 查找梦幻西游窗口（默认取面积最大者）
  [2] 截图（PrintWindow，不受遮挡）-> console_log/ocr_move_before.png
  [3] OCR 全屏文字，扫描对话特征词确认"点击是否成功弹窗"
  [4] 打印每个 OCR 结果的 (cx,cy) 与 Y-10 后的 (cx,cy-10)
  [5] 若指定了目标文字：取其 (cx,cy)，目标坐标 = (cx, cy-10)，
      调用 tool.mouse_move 闭环移动（默认不点击，安全），再截图 after.png

坐标体系：OCR 与 mouse_move 都用"游戏截图坐标系"（box 左上角为原点），一致。
"""
import sys
import time
import cv2
import numpy as np

import sub_function.tool as tool
from drive.win_capture import find_game_windows, bring_to_top, get_hwnd_by_id


DIALOG_KEYWORDS = [
    "我要", "离开", "取消", "确定", "请问", "客官", "欢迎", "需要",
    "交易", "修理", "领取", "寄售", "休息", "存钱", "购买", "对话",
    "你想要", "本店", "住宿", "歇息", "拜师", "收徒", "传送", "兑换",
    "回门派", "确定", "关闭",
]


def pick_window(wins, override=None):
    if override is not None and override in wins:
        return override
    # 默认取面积最大者
    best, best_area = None, -1
    for wid, box in wins.items():
        area = (box[2] - box[0]) * (box[3] - box[1])
        if area > best_area:
            best, best_area = wid, area
    return best


def main():
    args = sys.argv[1:]
    target = None
    wid_override = None
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--wid" and i + 1 < len(args):
            wid_override = int(args[i + 1]); i += 2
        else:
            rest.append(a); i += 1
    if rest:
        target = rest[0]

    print(f"[1] 查找窗口 ...", flush=True)
    wins = find_game_windows()
    print(f"    匹配窗口: {wins}")
    if not wins:
        print("    ✗ 未找到梦幻西游窗口，退出"); return 1
    wid = pick_window(wins, wid_override)
    box = wins[wid]
    print(f"    使用窗口 id={wid} box={box}")

    hwnd = get_hwnd_by_id(wid)
    if hwnd is not None:
        try:
            bring_to_top(hwnd, wait=0.2)
        except Exception:
            pass

    print(f"[2] 截图(PrintWindow) ...", flush=True)
    img = tool.screenshot(box, save_path="console_log/ocr_move_before.png")
    print(f"    截图尺寸: {img.size} -> console_log/ocr_move_before.png")

    print(f"[3] OCR 识别 + 对话窗口确认 ...", flush=True)
    arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    from drive.infer_ocr import ocr
    results = ocr(arr)
    print(f"    共识别 {len(results)} 处文字")
    before_texts = set()
    print(f"    {'文字':<16}{'中心(cx,cy)':<16}{'Y-10后(cx,cy-10)':<18}{'宽高(w,h)'}", flush=True)
    for text, center, size in results:
        before_texts.add(text)
        cx, cy = center
        print(f"    {text:<16}({cx:>4},{cy:>4})      ({cx:>4},{cy-10:>4})          {size}", flush=True)

    # 对话窗口确认：命中特征词即认为点击成功弹窗
    hit_kw = [kw for kw in DIALOG_KEYWORDS if any(kw in t for t in before_texts)]
    print(f"\n[3] 对话窗口判定: {'✅ 检测到对话特征词 ' + str(hit_kw) if hit_kw else '⚠️ 未命中对话特征词（可能无对话/需人工确认）'}", flush=True)

    if not target:
        print("\n[4] 未指定目标文字，仅做截图与坐标清单（不移动）。", flush=True)
        print("    如需移动，请用: test_ocr_move.py \"目标文字\"", flush=True)
        return 0

    # ── 步骤5：找目标并移动（统一走 tool.move_to_ocr_text，Y-10 偏移已内置）──
    print(f"\n[5] 调用 tool.move_to_ocr_text 查找「{target}」并闭环移动 ...", flush=True)
    t0 = time.time()
    res = tool.move_to_ocr_text(target, window_id=wid, y_offset=tool.OCR_Y_OFFSET,
                                repeat=6, click=False, interval=0.3,
                                save_after="console_log/ocr_move_after.png")
    print(f"    用时 {time.time()-t0:.1f}s", flush=True)

    if not res.get("found"):
        print(f"    ✗ OCR 未找到「{target}」，退出（请从[3]清单里挑一个）", flush=True)
        return 2
    print(f"    ✓ 命中「{res['matched_text']}」OCR中心{res['ocr_center']} -> 目标{res['target']}")
    print(f"    后截图: console_log/ocr_move_after.png")

    fg = res.get("final_game_cursor")
    tx, ty = res["target"]
    if fg is not None:
        gerr = ((fg[0] - tx) ** 2 + (fg[1] - ty) ** 2) ** 0.5
        print(f"\n    终态游戏内光标 = {fg}  距目标{res['target']}  {gerr:.1f}px")
        print(f"    判定: {'✅ 已精准移动到目标' if gerr <= 6 else '⚠️ 未完全收敛，请查看 after.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
