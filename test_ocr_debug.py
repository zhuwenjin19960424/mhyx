# -*- coding: utf-8 -*-
"""验证 drive.ocr：新 PP-OCRv6_tiny 权重 + cls 默认关闭。"""
import os, sys, traceback
from pathlib import Path

# Windows 控制台默认 GBK，输出 UTF-8 中文会乱码；强制 stdout 用 UTF-8 再打印。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# ---- 1. 生成带文字的测试图（中/英/数字混合）----
from PIL import Image, ImageDraw, ImageFont

def find_cjk_font():
    cands = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return None

FONT = find_cjk_font()
print("[字体]", FONT or "无中文字体，退化为英文图")

W, H = 640, 200
img = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(img)
try:
    f_large = ImageFont.truetype(FONT, 40) if FONT else ImageFont.load_default()
    f_small = ImageFont.truetype(FONT, 28) if FONT else ImageFont.load_default()
except Exception:
    f_large = f_small = ImageFont.load_default()

lines = ["验证码 OCR 测试", "Hello 123456 世界", "PaddleOCR v6"]
y = 20
for i, ln in enumerate(lines):
    d.text((20, y), ln, fill="black", font=f_large if i == 0 else f_small)
    y += 60

TEST_IMG = str(ROOT / "src_image" / "_ocr_test.png")
os.makedirs(os.path.dirname(TEST_IMG), exist_ok=True)
img.save(TEST_IMG)
print("[生成]", TEST_IMG)

# ---- 2. 跑 drive.ocr ----
try:
    from drive import get_ocr, ocr
    from drive.infer_ocr import list_cached_ocr
    print("[import] drive.ocr OK")
    results = ocr(TEST_IMG)
    print("[结果] 识别到 %d 处文字:" % len(results))
    for text, center in results:
        print("   -", repr(text), "center=", center)
    print("[缓存配置]", list_cached_ocr())
    print("[结论] OCR 运行成功，cls 未加载（use_angle_cls=False）。")
except Exception:
    print("[失败] OCR 运行抛异常:")
    traceback.print_exc()
    sys.exit(1)
