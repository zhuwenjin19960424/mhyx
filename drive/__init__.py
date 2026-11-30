# -*- coding: utf-8 -*-
"""
drive 包：驱动层(键鼠) + 模型推理层(YOLO / PaddleOCR)

本层集中所有"重资源"，供 sub_function 中的业务逻辑按需取用：
- 键鼠： Device / get_device() / release_device()   (Interception 设备单例)
- YOLO： get_model() / predict() / release_models()  (YOLO 模型按权重缓存)
- OCR：  get_ocr() / ocr() / release_ocr()           (PaddleOCR 按配置缓存)

业务逻辑不要自己 new Device 或重复加载模型，统一从这里拿，避免资源浪费。
"""

from .interception_wrapper import Device, get_device, release_device
from .infer_yolo import get_model, predict, release_models
from .infer_ocr import get_ocr, ocr, release_ocr
from .win_capture import (
    WindowInfo,
    find_window,
    find_windows,
    find_game_windows,
    get_hwnd_by_id,
    grab_region,
    bring_to_top,
    set_topmost,
    get_window_rect,
    get_client_rect,
    client_to_screen,
    get_window_info,
    capture_window,
    capture_game,
)

__all__ = [
    "Device",
    "get_device",
    "release_device",
    "get_model",
    "predict",
    "release_models",
    "get_ocr",
    "ocr",
    "release_ocr",
    # 窗口定位 / 置顶 / Win32 截图
    "WindowInfo",
    "find_window",
    "find_windows",
    "bring_to_top",
    "set_topmost",
    "get_window_rect",
    "get_client_rect",
    "client_to_screen",
    "get_window_info",
    "capture_window",
    "capture_game",
    # 业务层专用：多窗口查找 / 区域截图
    "find_game_windows",
    "get_hwnd_by_id",
    "grab_region",
]
