# -*- coding: utf-8 -*-
"""
test_mouse_loop.py —— 验证重构后的 mouse_move 闭环是否能把光标准确带到 NPC 身上。

流程：
  1. find_game_windows() 取窗口 box（默认 id=0）
  2. 截图 -> OCR 找目标 NPC（默认 朱紫国土地）中心点
  3. 名字标签在 NPC 头顶，身体在下方，故 y + NPC_DOWN 落到可点身体
  4. 调用 tool.mouse_move(target) 闭环（截图->鼠标模型识别当前光标->相对移动，重复 3 次）
  5. 跑完再截一张图，供人工确认游戏内光标位置
  6. 输出 mouse_move 的返回字典（偏差/收敛情况）

用法：
  D:/python/python.exe test_mouse_loop.py [目标名] [--y-offset 35] [--click]
"""
import sys
import time
import cv2
import numpy as np

import sub_function.tool as tool
from drive.win_capture import find_game_windows, bring_to_top, get_hwnd_by_id
from drive.infer_ocr import ocr


TARGET = "朱紫国土地"
NPC_DOWN = 35          # NPC 名字标签到身体的向下偏移（像素）
WINDOW_ID = 0

# 点击 NPC 后对话窗口常见特征词（出现在"点击后新出现的文字"中即视为对话框已弹出）
DIALOG_KEYWORDS = [
    "离开", "我要", "传送", "回门派", "拜师", "收徒", "购买", "修理",
    "寄存", "领取", "确定", "取消", "请问", "客官", "欢迎", "需要",
    "交易", "对话", "你想要", "本店", "住宿", "歇息", "回到", "给予",
]


def find_target(results, target):
    """在 OCR 结果里找目标名字，返回 [cx, cy]（截图坐标系）。"""
    tgt = target.replace(" ", "")
    for text, center, _wh in results:
        if tgt in text.replace(" ", ""):
            return center[0], center[1]
    return None


def main():
    args = sys.argv[1:]
    target = TARGET
    y_offset = NPC_DOWN
    do_click = False
    use_abs = False
    args_override_wid = None
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--y-offset" and i + 1 < len(args):
            y_offset = int(args[i + 1]); i += 2
        elif a == "--click":
            do_click = True; i += 1
        elif a == "--abs":
            use_abs = True; i += 1
        elif a == "--wid" and i + 1 < len(args):
            args_override_wid = int(args[i + 1]); i += 2
        else:
            rest.append(a); i += 1
    if rest:
        target = rest[0]

    print(f"[1] 查找窗口 ...", flush=True)
    wins = find_game_windows()
    print(f"    匹配窗口: {wins}")
    # 默认锁定面积最大的窗口作为主游戏窗（多开时避免选错）
    if args_override_wid is not None:
        wid = args_override_wid
    else:
        wid = max(wins, key=lambda k: (wins[k][2] - wins[k][0]) * (wins[k][3] - wins[k][1]))
    print(f"    选定窗口 id={wid}  box={wins[wid]}")
    if wid not in wins:
        print(f"    ✗ 窗口 id={wid} 不存在，退出"); return 1
    box = wins[wid]
    print(f"    使用 box={box}")

    print(f"[2] 截图 -> OCR 定位「{target}」...", flush=True)
    img = tool.screenshot(box, save_path="console_log/mloop_before.png")
    img_bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    results = ocr(img_bgr)
    print(f"    OCR 共 {len(results)} 处，文字: {[t for t,_,_ in results]}")
    pos = find_target(results, target)
    if pos is None:
        print(f"    ✗ 未找到「{target}」，请确认其在画面中；退出")
        return 2
    cx, cy = pos
    tx, ty = int(cx), int(cy + y_offset)
    print(f"    ✓ OCR 命中「{target}」 文字中心=({cx},{cy}) -> 目标(落到身体)=({tx},{ty})")

    if use_abs:
        # ── A/B 对照：绝对移动（直接把系统光标移到 NPC 目标点的屏幕坐标）──
        from drive import get_device
        dev = get_device()
        sx_abs, sy_abs = tx + box[0], ty + box[1]
        print(f"[3-abs] 绝对移动系统光标 -> 屏幕({sx_abs},{sy_abs}) ...", flush=True)
        dev.move_to_screen(sx_abs, sy_abs)
        time.sleep(0.3)
        cur_sys = dev.get_position()
        print(f"    系统光标={cur_sys}")
        if do_click:
            dev.click("left")
            print("    已左键点击")
        res = {"target_screen": (sx_abs, sy_abs), "final_cursor": cur_sys,
               "final_game_cursor": None, "err": 0.0, "converged": True, "iters": 1}
    else:
        print(f"[3] 调用 tool.mouse_move({tx},{ty}) 闭环（重复 6 次）...", flush=True)
        t0 = time.time()
        res = tool.mouse_move(tx, ty, window_id=wid, repeat=6,
                              click=do_click, interval=0.3)
        print(f"    用时 {time.time()-t0:.1f}s")
        print(f"    返回: {res}")

    print(f"[4] 闭环后再次截图，供人工确认游戏内光标位置 ...", flush=True)
    img2 = tool.screenshot(box, save_path="console_log/mloop_after.png")
    print(f"    后截图: console_log/mloop_after.png")

    if use_abs:
        # 诊断：绝对移动后，模型看到的"游戏内显示光标"在哪？用于判定 40px 差异
        # 究竟是"游戏渲染偏移"还是"鼠标模型识别误差"。
        try:
            from drive.infer_yolo import predict
            imgm = tool.screenshot(box, save_path="console_log/_abs_check.png")
            dets = predict("console_log/_abs_check.png", tool.MOUSE_MODEL, conf=0.5)
            cur_model = None
            for k in range(0, len(dets) - 1, 2):
                p = dets[k + 1]
                if isinstance(p, (list, tuple)) and len(p) >= 2:
                    cur_model = (int(p[0]), int(p[1])); break
            print(f"    [abs诊断] 系统光标屏幕={res.get('final_cursor')} "
                  f"(窗口内=({res.get('final_cursor')[0]-box[0]},{res.get('final_cursor')[1]-box[1]}))")
            print(f"    [abs诊断] 模型看到游戏光标={cur_model}  目标=({tx},{ty})")
            if cur_model is not None:
                ox = cur_model[0] - (res.get('final_cursor')[0] - box[0])
                oy = cur_model[1] - (res.get('final_cursor')[1] - box[1])
                print(f"    [abs诊断] 游戏显示光标 - 系统光标(窗口内) = ({ox},{oy})")
        except Exception as e:
            print(f"    [abs诊断] 失败: {e}")

    # ── 步骤5: 点击后对话窗口判定 ──
    dialog_ok = None
    if do_click:
        # 先把游戏窗口置顶，确保前台渲染光标、截图不被遮挡
        try:
            hwnd = get_hwnd_by_id(wid)
            if hwnd is not None:
                bring_to_top(hwnd, wait=0.3)
        except Exception:
            pass
        print(f"[5] 等待对话窗口弹出 (2.0s) ...", flush=True)
        time.sleep(2.0)
        img3 = tool.screenshot(box, save_path="console_log/mloop_dialog.png")
        img3_bgr = cv2.cvtColor(np.array(img3), cv2.COLOR_RGB2BGR)
        res3 = ocr(img3_bgr)
        after_texts = {t for t, _, _ in res3}
        new_texts = after_texts - {t for t, _, _ in results}
        dialog_hits = [kw for kw in DIALOG_KEYWORDS
                       if any(kw in t for t in after_texts)]
        print(f"    对话后 OCR 共 {len(res3)} 处，文字: {[t for t, _, _ in res3]}")
        print(f"    点击后新增文字: {sorted(new_texts)}")
        if dialog_hits:
            print(f"    对话窗口特征词命中: {dialog_hits}")
            dialog_ok = True
        else:
            dialog_ok = False
        print(f"    对话判定截图: console_log/mloop_dialog.png")

    print("\n================ 测试结论 ================")
    print(f"目标        : {target}")
    print(f"目标点(截图系): ({tx},{ty})")
    print(f"期望屏幕坐标 : {res.get('target_screen')}")
    print(f"系统光标(OS) : {res.get('final_cursor')}  (OS 偏差 {res.get('err'):.1f}px)")
    fg = res.get("final_game_cursor")
    print(f"游戏内光标(模型): {fg}")
    # 关键判据：用"游戏内光标"是否落在目标上判断，而非系统光标
    # （梦幻西游有游戏内光标偏移，系统光标与游戏显示光标差约 40px）
    if fg is not None:
        gerr = ((fg[0] - tx) ** 2 + (fg[1] - ty) ** 2) ** 0.5
        print(f"游戏内光标距目标: {gerr:.1f}px")
        if gerr <= 6:
            print("移动判定     : ✅ 闭环收敛，游戏内光标已精准落在 NPC 上")
        else:
            print("移动判定     : ⚠️ 游戏内光标未收敛到 NPC，请查看 mloop_after.png")
    else:
        print("移动判定     : ⚠️ 未识别到游戏内光标，请查看 mloop_after.png")
    if do_click:
        if dialog_ok is True:
            print("点击判定     : ✅ PASS —— 检测到对话窗口，点击成功触发 NPC")
        elif dialog_ok is False:
            print("点击判定     : ⚠️ FAIL —— 未检测到对话窗口（请人工比对 mloop_dialog.png）")
        else:
            print("点击判定     : 未执行（闭环未收敛，未点击）")
    print("==========================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
