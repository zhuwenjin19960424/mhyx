# -*- coding: utf-8 -*-
"""YOLOv7 推理验证 + 画框标记。

验证对象（均为 YOLOv7 格式权重）:
  1) model/code.pt  (验证码模型)  ->  console_log/Snipaste_2026-09-13_13-59-24.jpg
  2) model/mouse.pt (鼠标模型)    ->  console_log/after_click_cash.png

输出标记图到 yolo_marked/。同时交叉调用项目 API drive.predict 校验一致性。
"""
import sys
import os
import functools
import traceback

ROOT = "E:/codex_result"
YOLOV7 = os.path.join(ROOT, "yolov7")
if YOLOV7 not in sys.path:
    sys.path.insert(0, YOLOV7)

import torch
torch.load = functools.partial(torch.load, weights_only=False)
from models.experimental import attempt_load
from utils.general import non_max_suppression, scale_coords, check_img_size
from utils.datasets import letterbox
from utils.torch_utils import select_device
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def infer_boxes(source, model_path, conf=0.5, iou=0.45, imgsz=640, device="cpu"):
    dev = select_device(device)
    model = attempt_load(model_path, map_location=dev)
    model.to(dev)
    stride = int(model.stride.max()) if hasattr(model, "stride") else 32
    imgsz = check_img_size(imgsz, s=stride)
    img0 = cv2.imread(source)
    if img0 is None:
        raise FileNotFoundError(source)
    img = letterbox(img0, imgsz, stride=stride)[0]
    img = img[:, :, ::-1].transpose(2, 0, 1)  # BGR->RGB->CHW
    img = np.ascontiguousarray(img)
    img = torch.from_numpy(img).to(dev).float() / 255.0
    if img.ndimension() == 3:
        img = img.unsqueeze(0)
    with torch.no_grad():
        pred = model(img, augment=False)[0]
    pred = non_max_suppression(pred, conf, iou, None, False, 300)
    names = getattr(model, "names", {}) or {}
    boxes = []
    for det in pred:
        if len(det):
            det[:, :4] = scale_coords(img.shape[2:], det[:, :4], img0.shape).round()
            for *xyxy, cf, cls in det:
                x1, y1, x2, y2 = (float(v) for v in xyxy)
                boxes.append((names[int(cls)], float(cf), x1, y1, x2, y2))
    return img0, boxes


def load_font(size=18):
    for f in ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_and_save(img0, boxes, out_path, font):
    img = Image.fromarray(cv2.cvtColor(img0, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(img)
    W, H = img.size
    scale = max(1, int(round(min(W, H) / 800)))
    lw = max(2, scale * 2)
    for name, cf, x1, y1, x2, y2 in boxes:
        d.rectangle([x1, y1, x2, y2], outline=(255, 0, 0), width=lw)
        label = f"{name} {cf:.2f}"
        tw = d.textlength(label, font=font)
        th = font.size
        d.rectangle([x1, y1 - th - 4, x1 + tw + 6, y1], fill=(255, 0, 0))
        d.text((x1 + 3, y1 - th - 2), label, fill=(255, 255, 255), font=font)
    img.save(out_path)
    return out_path


def main():
    tasks = [
        ("验证码模型", "E:/codex_result/model/code.pt",
         "E:/codex_result/console_log/Snipaste_2026-09-13_13-59-24.jpg"),
        ("鼠标模型", "E:/codex_result/model/mouse.pt",
         "E:/codex_result/console_log/after_click_cash.png"),
    ]
    OUT = os.path.join(ROOT, "yolo_marked")
    os.makedirs(OUT, exist_ok=True)
    font = load_font(18)
    for label, mp, imgp in tasks:
        print(f"\n=== {label} ===")
        try:
            img0, boxes = infer_boxes(imgp, mp, conf=0.5)
            print(f"  检测到 {len(boxes)} 个目标:")
            for n, c, *b in boxes:
                print(f"   - {n}  conf={c:.3f}  box=({b[0]:.0f},{b[1]:.0f})-({b[2]:.0f},{b[3]:.0f})")
            base = os.path.splitext(os.path.basename(imgp))[0]
            outp = os.path.join(OUT, f"{base}_yolov7_marked.png")
            draw_and_save(img0, boxes, outp, font)
            print(f"  标记图已保存: {outp}")
            # 交叉校验项目 API
            try:
                sys.path.insert(0, ROOT)
                from drive import predict
                dets = predict(imgp, mp, conf=0.5)
                print(f"  [交叉] drive.predict 返回 {len(dets) // 2} 个目标: {dets}")
            except Exception as e2:
                print(f"  [交叉] drive.predict 调用失败: {type(e2).__name__}: {e2}")
        except Exception as e:
            print(f"  [失败] {type(e).__name__}: {e}")
            traceback.print_exc()


if __name__ == "__main__":
    main()
