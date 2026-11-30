# -*- coding: utf-8 -*-
"""
debug_ocr_click.py —— 截图 → OCR 找按钮 → 鼠标左键点击（全链路调试）

流程:
1. 找【梦幻西游】窗口并置顶（drive.win_capture）
2. Win32 截图（capture_window，坐标自动保留）
3. OCR 识别图中全部文字并打印（drive.infer_ocr.ocr）
4. 查找目标文字（默认「下一步」，忽略空白做包含匹配）；
   OCR 对按钮文字识别不稳定（实测把「下一步」识别成「步」/「苏」/漏检）时，
   自动回退到模板匹配（cv2.matchTemplate，模板默认取自 console_log/window_capture_test.png
   右下角按钮区域，可用 --template 指定其它模板图）
5. 客户区相对坐标 → 屏幕绝对坐标（client_to_screen）
6. Interception 鼠标左键点击一次（get_device + move_to_screen + click）

用法:
    D:/python/python.exe drive/debug_ocr_click.py [窗口关键字] [目标文字] [--template 模板图] [--box 左,上,右,下]
    例: D:/python/python.exe drive/debug_ocr_click.py 梦幻西游 下一步
"""

import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):          # 避免管道里中文乱码
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image

from drive import get_device
from drive.win_capture import find_window, bring_to_top, capture_window, client_to_screen
from drive.infer_ocr import ocr

# 默认模板：保存的梦幻西游公告页截图右下角「下一步」按钮区域
_DEFAULT_TEMPLATE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "console_log", "window_capture_test.png")
_DEFAULT_BOX = (640, 575, 790, 630)             # 以 OCR「步」字 bbox(714,591)-(741,613) 外扩


def find_text(results, target, assume_icon_above=True):
    """在 OCR 结果里找包含目标文字(忽略空白)的条目，返回 (原文字, 中心, extra)。

    兼容两种 extra 形态：
      - 四边形 poly：[[x,y],...]（debug_ocr_click 本地解析 / 旧格式），优先用其精确推算；
      - [width, height]：drive.ocr 新格式（仅宽高），用文字中心+文字高推算。
    若 assume_icon_above=True，按"图标+文字"按钮结构修正中心：
        按钮中心 y = 文字顶 - 0.4 * 文字高（OCR 文字中心在按钮下半部，需上移到整体中心）。
    若 assume_icon_above=False，则中心 = 文字中心。
    """
    target_clean = target.replace(" ", "").replace("\u3000", "")
    for item in results:
        text = item[0]
        center = item[1]
        extra = item[2] if len(item) > 2 else None
        t = text.replace(" ", "").replace("\u3000", "")
        if not t:                            # 跳过空串：'' in target 恒为 True 会误命中
            continue
        if target_clean in t or t in target_clean:
            cx, cy = center[0], center[1]
            # 判断 extra 是四边形(四边形顶点)还是 [w, h]
            poly = None
            if extra is not None:
                try:
                    if (len(extra) >= 4 and isinstance(extra[0], (list, tuple))
                            and len(extra[0]) >= 2):
                        poly = extra
                except TypeError:
                    poly = None
            if assume_icon_above:
                if poly is not None:
                    xs = [float(p[0]) for p in poly]
                    ys = [float(p[1]) for p in poly]
                    text_h = max(ys) - min(ys)
                    btn_cx = (min(xs) + max(xs)) / 2.0
                    btn_cy = min(ys) - text_h * 0.4
                    return text, [int(round(btn_cx)), int(round(btn_cy))], poly
                elif extra is not None and len(extra) == 2:
                    w, h = extra
                    btn_cx = cx
                    btn_cy = (cy - h / 2.0) - h * 0.4   # 文字顶 - 0.4*文字高
                    return text, [int(round(btn_cx)), int(round(btn_cy))], extra
            return text, center, extra
    return None


def find_button_by_template(live_img, template_path, box, thr=0.6):
    """cv2 模板匹配兜底：在实时截图里找按钮，返回中心 [cx, cy] 或 None。

    :param live_img:    实时截图 PIL Image（与模板同分辨率语义，均为客户区内容）
    :param template_path: 模板来源图（默认保存的公告页截图）
    :param box:         模板裁剪区域 (left, top, right, bottom)
    :param thr:         匹配度阈值，低于则视为未找到
    """
    import cv2

    src = Image.open(template_path)
    templ = np.array(src.crop(box).convert("L"))
    live = np.array(live_img.convert("L"))
    if templ.shape[0] >= live.shape[0] or templ.shape[1] >= live.shape[1]:
        return None
    res = cv2.matchTemplate(live, templ, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    th, tw = templ.shape[:2]
    if max_val < thr:
        print(f"    模板匹配度 {max_val:.3f} < 阈值 {thr}，视为未找到")
        return None
    cx, cy = max_loc[0] + tw // 2, max_loc[1] + th // 2
    print(f"    模板匹配命中 匹配度={max_val:.3f} 模板区域={box} 按钮中心=({cx},{cy})")
    return [cx, cy]


def main():
    # 解析参数: [窗口关键字] [目标文字] [--template 模板] [--box 左,上,右,下]
    args = [a for a in sys.argv[1:]]
    keyword, target = "梦幻西游", "下一步"
    template_path, box = _DEFAULT_TEMPLATE, _DEFAULT_BOX
    rest = []
    i = 0
    while i < len(args):
        if args[i] == "--template" and i + 1 < len(args):
            template_path = args[i + 1]
            i += 2
        elif args[i] == "--box" and i + 1 < len(args):
            box = tuple(int(v) for v in args[i + 1].split(","))
            i += 2
        else:
            rest.append(args[i])
            i += 1
    if rest:
        keyword = rest[0]
    if len(rest) > 1:
        target = rest[1]

    print(f"[1] 查找窗口: {keyword}")
    hwnd, title = find_window(keyword)
    print(f"    hwnd=0x{hwnd:X}  title={title!r}")

    info = bring_to_top(hwnd)
    print(f"    窗口信息: rect={info.rect} client_origin={info.client_origin} size={info.size}")

    print("[2] Win32 截图 ...")
    img, rect = capture_window(hwnd)
    if img is None:
        print("    ✗ 截图失败")
        return 1
    print(f"    截图尺寸: {img.size}  rect={rect}")

    print(f"[3] OCR 识别（目标: {target}）...")
    # 直接用 PaddleOCR 拿 rec_polys 完整四边形（drive.ocr 只返回中心点）
    from drive.infer_ocr import get_ocr
    engine = get_ocr(lang="ch", use_angle_cls=False)
    raw = engine.ocr(np.array(img))
    results = []                                       # [(text, center, poly), ...]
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
            cx = int(round(sum(xs) / len(xs)))
            cy = int(round(sum(ys) / len(ys)))
            results.append((text, [cx, cy], [[xs[i], ys[i]] for i in range(len(xs))]))
    print(f"    识别到 {len(results)} 处文字:")
    for text, center, poly in results:
        print(f"      {text!r}  文字中心={center}  "
              f"bbox=({min(p[0] for p in poly):.0f},{min(p[1] for p in poly):.0f})-"
              f"({max(p[0] for p in poly):.0f},{max(p[1] for p in poly):.0f})")

    hit = find_text(results, target, assume_icon_above=True)
    center = None
    if hit is not None:
        text, center, poly = hit
        text_y = int(round(min(p[1] for p in poly)))
        text_h = int(round(max(p[1] for p in poly) - min(p[1] for p in poly)))
        print(f"    ✓ OCR 命中: {text!r}  文字高={text_h}px 按钮中心={center} "
              f"(从文字顶 y={text_y} 向上推算)")
    else:
        print(f"    OCR 未完整命中「{target}」（可能识别为单字/近似字），改用模板匹配兜底 ...")
        center = find_button_by_template(img, template_path, box)

    if center is None:
        print("    ✗ 未定位到目标按钮，本次不点击")
        return 1
    cx, cy = center
    sx, sy = client_to_screen(hwnd, cx, cy)
    print(f"[4] 客户区({cx},{cy}) -> 屏幕绝对({sx},{sy})")

    dev = get_device()
    if dev is None:
        print("    ✗ 键鼠设备不可用，跳过点击")
        return 1
    print(f"[5] 鼠标左键点击 ({sx},{sy}) ...")
    dev.move_to_screen(sx, sy)
    time.sleep(0.2)
    print(f"    移动到位，当前鼠标位置={dev.get_position()}")
    dev.click("left")
    print("    ✓ 左键点击完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
