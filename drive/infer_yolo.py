# -*- coding: utf-8 -*-
"""
YOLOv7 推理模块（drive 层），基于克隆的 WongKinYiu/yolov7 源码（E:/codex_result/yolov7）。

说明：
- 旧版使用 ultralytics(YOLOv8) 已弃用；本项目模型（验证码模型=code.pt / 鼠标模型=mouse.pt）均为 YOLOv7 格式，
  必须用 YOLOv7 源码的 models/utils 包加载，ultralytics 无法解析其 weights（No module named 'models'）。
- 模型按权重路径缓存，同一 .pt 全程只加载一次，省去反复申请显存；
- 推理加 RLock 互斥，避免多线程(多个业务任务)同时抢占；
- torch 必须在 paddle 之前 import（同进程共存避免 DLL 冲突），本模块在顶部 import torch。

典型用法：
    from drive import predict
    dets = predict(src_image, conf=0.5)                   # 默认权重 model/yolov7.pt
    dets = predict(src_image, "model/code.pt")  # 或显式指定 YOLOv7 权重（验证码模型）
"""
import os
import sys
import threading
import functools
from pathlib import Path

# 项目根目录 (drive/ 的上一级 = E:\\codex_result)
_ROOT = Path(__file__).resolve().parents[1]
# 克隆的 YOLOv7 源码根目录（提供 models / utils 包）
_YOLOV7_DIR = str(_ROOT / "yolov7")
_MODEL_DIR = _ROOT / "model"

# 把克隆的 yolov7 加到 sys.path，使 `import models` / `from utils...` 可用
if _YOLOV7_DIR not in sys.path:
    sys.path.insert(0, _YOLOV7_DIR)

# torch 必须在 paddle 之前 import（同进程共存时避免 DLL 冲突）
import torch
import numpy as np
import cv2

# torch>=2.6 起 torch.load 默认 weights_only=True，而 YOLOv7 权重是 pickled 模型对象，
# 必须显式关掉，否则加载会抛 WeightsUnpickler 错误。
_orig_torch_load = torch.load
torch.load = functools.partial(_orig_torch_load, weights_only=False)

from models.experimental import attempt_load
from utils.general import non_max_suppression, scale_coords, check_img_size
from utils.datasets import letterbox
from utils.torch_utils import select_device

# 默认预训练权重（YOLOv7 官方 yolov7.pt）。本环境无法联网下载，需自行放入 model/；
# 业务通常使用显式路径指向具体任务模型（如 model/code.pt 验证码模型 / model/mouse.pt 鼠标模型）。
# 注：旧的 model/yolo26n.pt 是 YOLOv8 格式，已弃用，不再支持。
_DEFAULT_MODEL = str(_MODEL_DIR / "yolov7.pt")

# 按路径缓存的模型实例（含 device）
_model_cache = {}
# 可重入锁：predict 内部会调用 get_model，需用 RLock 避免死锁
_model_lock = threading.RLock()


def get_model(path=None, device="cpu"):
    """按权重路径获取(懒加载并缓存) YOLOv7 模型实例。path 为 None 时用默认权重。"""
    path = path or _DEFAULT_MODEL
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"YOLOv7 模型权重不存在: {path}\n"
            f"  · 可显式传入权重路径（如 model/code.pt 验证码模型 / model/mouse.pt 鼠标模型）；\n"
            f"  · 或把官方 yolov7.pt 放入 model/ 作为默认权重。\n"
            f"  · 注意 model/yolo26n.pt 是 YOLOv8 格式，已弃用，不支持。"
        )
    with _model_lock:
        if path not in _model_cache:
            dev = select_device(device)
            model = attempt_load(path, map_location=dev)  # 内部 torch.load 已兼容 weights_only
            model.to(dev)
            _model_cache[path] = (model, dev)
        return _model_cache[path][0]


def predict(source, path=None, conf=0.5, iou=0.45, device="cpu",
            classes=None, max_det=300, imgsz=640, augment=False):
    """
    对 source 执行检测，并把结果预处理成「类别名 + 中心点」交替的扁平列表。

    :param source:  图片路径（第一个位置参数）
    :param path:    .pt 权重路径；为 None 时用默认 model/yolov7.pt
    :param conf:    置信度阈值（默认 0.5）
    :param iou:     NMS 的 IoU 阈值（默认 0.45）
    :param device:  'cpu' / '0' 等，透传给 select_device
    :param classes: 仅保留的类别 id 列表（None=全部）
    :param max_det: 单图最大检测数（默认 300）
    :param imgsz:   推理输入尺寸（默认 640，会按 stride 对齐）
    :param augment: 是否使用测试时增强
    :return: list，形如 ["类别名", [cx, cy], "类别名", [cx, cy], ...]
             没有任何检测时返回空 list。中心坐标为整数像素坐标。
    """
    with _model_lock:
        model = get_model(path, device=device)
        dev = next(model.parameters()).device
        stride = int(model.stride.max()) if hasattr(model, "stride") else 32
        imgsz = check_img_size(imgsz, s=stride)

        img0 = cv2.imread(source)
        if img0 is None:
            raise FileNotFoundError(f"图片不存在或无法读取: {source}")

        # 预处理：letterbox -> BGR2RGB -> CHW -> float/255
        img = letterbox(img0, imgsz, stride=stride)[0]
        img = img[:, :, ::-1].transpose(2, 0, 1)  # BGR -> RGB -> CHW
        img = np.ascontiguousarray(img)
        img = torch.from_numpy(img).to(dev).float() / 255.0
        if img.ndimension() == 3:
            img = img.unsqueeze(0)

        with torch.no_grad():
            pred = model(img, augment=augment)[0]

        # 注意：YOLOv7 的 non_max_suppression 参数名为 agnostic(非 agnostic_nms)，
        # 且无 max_det 形参（内部固定 300），与 ultralytics 不同。
        pred = non_max_suppression(pred, conf, iou, classes, agnostic=False)

        names = getattr(model, "names", None) or {}
        out = []
        for det in pred:
            if len(det):
                det[:, :4] = scale_coords(img.shape[2:], det[:, :4], img0.shape).round()
                for *xyxy, cf, cls in det:
                    x1, y1, x2, y2 = (float(v) for v in xyxy)
                    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    name = names[int(cls)] if isinstance(names, (list, dict)) else str(int(cls))
                    out.append(name)
                    out.append([int(round(cx)), int(round(cy))])
        return out


def release_models():
    """清空模型缓存（程序退出或需换权重时调用）。"""
    with _model_lock:
        _model_cache.clear()


def list_cached_models():
    """返回当前已缓存的权重路径列表。"""
    return list(_model_cache.keys())
