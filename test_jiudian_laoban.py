# -*- coding: utf-8 -*-
"""
test_jiudian_laoban.py —— 端到端测试：截图 → OCR 找【酒店老板】 → 移动点击 → 判定对话窗口

流程:
  1. 找【梦幻西游】窗口并置顶
  2. Win32 截图(前) 并 OCR，找目标文字【酒店老板】(用文字中心作为点击坐标，NPC 名字标签无需上移)
  3. 客户区坐标 → 屏幕绝对 → Interception 移动 + 左键点击
  4. 等待对话框弹出(~2s)
  5. 二次截图(后) 并 OCR，判定是否出现"对话窗口"
     - 判定规则: 点击后新出现的文字里包含对话窗口特征词(如 我要/离开/请问/客官/寄售/休息/存钱 等)
     - 同时把前后两张截图存到 console_log/ 作为人工复核证据
  6. 打印 PASS/FAIL 并释放设备

用法:
  D:/python/python.exe test_jiudian_laoban.py [窗口关键字=梦幻西游] [目标=酒店老板]

注意: 必须在【非沙箱 + 梦幻西游窗口已开 + Interception 驱动就绪】下运行。
"""
import os
import re
import sys
import time
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)

import numpy as np
from PIL import Image

from drive import get_device, release_device
from drive.win_capture import find_window, bring_to_top, capture_window, client_to_screen
from drive.infer_ocr import get_ocr
from drive.debug_ocr_click import find_text

# 对话窗口常见特征词(出现在"点击后新出现的文字"中即视为对话框已弹出)
DIALOG_KEYWORDS = [
    "我要", "离开", "取消", "确定", "请问", "客官", "欢迎", "需要",
    "交易", "修理", "领取", "寄售", "休息", "存钱", "购买", "对话",
    "你想要", "本店", "住宿", "歇息", "拜师", "收徒", "学习", "修炼",
    "打造", "鉴定", "传送", "兑换", "加入", "查看", "介绍", "回门派",
    "回师门", "任务", "领养", "放生", "携带", "强化", "合成", "上交",
]


def parse_ocr(raw):
    """把 PaddleOCR 原始结果解析成 [(text, center, poly), ...]"""
    results = []
    for item in (raw if isinstance(raw, list) else [raw]):
        if not isinstance(item, dict):
            continue
        texts = item.get("rec_texts") or []
        polys = item.get("rec_polys") or item.get("dt_polys") or []
        for text, poly in zip(texts, polys):
            if poly is None or len(poly) < 4:
                continue
            try:
                xs = [float(p[0]) for p in poly]
                ys = [float(p[1]) for p in poly]
            except (TypeError, ValueError):
                continue
            cx = int(round((min(xs) + max(xs)) / 2.0))
            cy = int(round((min(ys) + max(ys)) / 2.0))
            results.append((text, [cx, cy], poly))
    return results


def clean(s):
    return s.replace(" ", "").replace("\u3000", "")


def capture_ocr(hwnd, save_path):
    img, rect = capture_window(hwnd)
    if img is None:
        return None, None, None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = save_path.format(stamp=stamp)
    img.save(path)
    print(f"    截图已存: {path}  (尺寸 {img.size})")
    engine = get_ocr(lang="ch", use_angle_cls=False)
    raw = engine.ocr(np.array(img))
    results = parse_ocr(raw)
    return img, results, path


def parse_coords(texts):
    """从 OCR 文字里提取角色地图坐标(如 长寿村[60,138])，用于判断是否点空导致角色移动。"""
    for t in texts:
        m = re.search(r'([\u4e00-\u9fff]+)\[(\d+),(\d+)\]', t)
        if m:
            return (m.group(1), int(m.group(2)), int(m.group(3)))
    return None


def main():
    args = sys.argv[1:]
    keyword = "梦幻西游"
    target = "酒店老板"
    y_offset = 0          # 点击点在命中中心基础上的 y 偏移(像素，正=向下)。NPC 名字标签在头顶，身体在下方，需向下偏移才能点中
    no_click = False      # --no-click: 只移动鼠标、不点击，用于验证移动落点精度
    i = 0
    rest = []
    while i < len(args):
        if args[i] == "--y-offset" and i + 1 < len(args):
            y_offset = int(args[i + 1]); i += 2
        elif args[i] == "--npc" and y_offset == 0:
            y_offset = 35; i += 1
        elif args[i] == "--no-click":
            no_click = True; i += 1
        else:
            rest.append(args[i]); i += 1
    if rest:
        keyword = rest[0]
    if len(rest) > 1:
        target = rest[1]

    outdir = os.path.join(REPO, "console_log")
    os.makedirs(outdir, exist_ok=True)
    before_path = os.path.join(outdir, f"jiudian_before_{{stamp}}.png")
    after_path = os.path.join(outdir, f"jiudian_after_{{stamp}}.png")

    print(f"[1] 查找窗口: {keyword}")
    hwnd, title = find_window(keyword)
    print(f"    hwnd=0x{hwnd:X}  title={title!r}")

    info = bring_to_top(hwnd)
    print(f"    窗口信息: rect={info.rect} client_origin={info.client_origin} size={info.size}")

    # ── 步骤1+2: 前截图 + OCR 找目标 ──
    print(f"[2] 前截图 + OCR 识别（目标: {target}）...")
    img, before_res, before_file = capture_ocr(hwnd, before_path)
    if img is None:
        print("    ✗ 截图失败，终止")
        return 1

    before_texts = {clean(t) for t, _, _ in before_res}
    print(f"    前 OCR 共 {len(before_res)} 处，文字: {[t for t,_,_ in before_res]}")

    hit = find_text(before_res, target, assume_icon_above=False)  # NPC 名字标签用文字中心
    if hit is None:
        print(f"    ✗ 未找到「{target}」，本次不点击 (可用 --template 模板兜底，本脚本未内置)")
        return 2
    t_text, center, _ = hit
    cx, cy = center
    if y_offset:
        cy += y_offset
        print(f"    应用 NPC 向下偏移 y+{y_offset} -> 点击坐标(客户区)=({cx},{cy})")
    else:
        print(f"    ✓ OCR 命中「{t_text}」 点击坐标(客户区)=({cx},{cy})")

    # ── 步骤3: 移动(可选点击) ──
    sx, sy = client_to_screen(hwnd, cx, cy)
    print(f"[3] 客户区({cx},{cy}) -> 屏幕绝对({sx},{sy})")
    dev = get_device()
    if dev is None:
        print("    ✗ 键鼠设备不可用，终止")
        return 3

    if no_click:
        # 仅移动模式：把鼠标移到目标坐标，读回真实光标位置做精度验证
        print(f"[4] 仅移动模式（不点击）: 移动鼠标到 ({sx},{sy}) ...")
        dev.move_to_screen(sx, sy)
        time.sleep(0.3)
        actual = dev.get_position()
        ax, ay = actual if isinstance(actual, (tuple, list)) else (None, None)
        print(f"    移动后真实光标位置 = {actual}")
        if ax is not None:
            err_x = ax - sx
            err_y = ay - sy
            err_dist = (err_x ** 2 + err_y ** 2) ** 0.5
            print(f"    目标-实际 偏差: Δx={err_x:+d}  Δy={err_y:+d}  距离={err_dist:.1f}px")
        print("\n================ 移动结果 ================")
        print(f"目标        : {target}")
        print(f"期望屏幕坐标: ({sx},{sy})")
        print(f"实际光标位置: {actual}")
        if ax is not None and err_dist is not None:
            if err_dist <= 8:
                print(f"判定        : ✅ MOVE_OK —— 落点误差 {err_dist:.1f}px ≤ 8px，移动精准")
                result = 0
            else:
                print(f"判定        : ⚠️ MOVE_ERR —— 落点误差 {err_dist:.1f}px > 8px，存在偏移")
                result = 6
        else:
            result = 6
        print(f"前截图      : {before_file}")
        print("==========================================")
        release_device()
        return result

    print(f"[4] 鼠标左键点击 ({sx},{sy}) ...")
    dev.move_to_screen(sx, sy)
    time.sleep(0.25)
    print(f"    移动到位，当前鼠标位置={dev.get_position()}")
    dev.click("left")
    print("    ✓ 左键点击完成")

    # ── 步骤4: 等待对话框 ──
    print("[5] 等待对话框弹出 (2.0s) ...")
    time.sleep(2.0)

    # ── 步骤5: 后截图 + 判定对话窗口 ──
    print("[6] 后截图 + 判定对话窗口 ...")
    img2, after_res, after_file = capture_ocr(hwnd, after_path)
    if img2 is None:
        print("    ✗ 后截图失败，无法判定")
        return 4
    after_texts = {clean(t) for t, _, _ in after_res}
    print(f"    后 OCR 共 {len(after_res)} 处，文字: {[t for t,_,_ in after_res]}")

    new_texts = after_texts - before_texts
    dialog_hits = [kw for kw in DIALOG_KEYWORDS if any(kw in t for t in new_texts)]

    # 角色位移诊断：点击后地图坐标变化过大说明点在了空地(角色自动寻路)，NPC 未触发
    before_coords = parse_coords(before_texts)
    after_coords = parse_coords(after_texts)
    moved = None
    if before_coords and after_coords and before_coords[0] == after_coords[0]:
        dx = after_coords[1] - before_coords[1]
        dy = after_coords[2] - before_coords[2]
        if abs(dx) > 3 or abs(dy) > 3:
            moved = (dx, dy)

    print("\n================ 测试结果 ================")
    print(f"目标        : {target}")
    print(f"点击坐标    : 客户区({cx},{cy}) -> 屏幕({sx},{sy})")
    print(f"前截图      : {before_file}")
    print(f"后截图      : {after_file}")
    print(f"点击后新增文字: {sorted(new_texts)}")
    if dialog_hits:
        print(f"对话窗口特征词命中: {dialog_hits}")
        print("判定        : ✅ PASS —— 检测到对话窗口，测试成功")
        result = 0
    else:
        print("对话窗口特征词: 未命中")
        if moved:
            print(f"角色位移诊断: 地图坐标 {before_coords} -> {after_coords} (Δ={moved})")
            print("判定        : ⚠️ FAIL —— 疑似点空导致角色移动，NPC 未触发；"
                  f"请加大 --y-offset（当前 {y_offset}）重试")
        else:
            print("判定        : ⚠️ FAIL —— 未检测到对话窗口（请人工比对前后截图确认）")
        result = 5
    print("==========================================")

    release_device()
    return result


if __name__ == "__main__":
    sys.exit(main())
