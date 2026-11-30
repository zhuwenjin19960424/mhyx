# -*- coding: utf-8 -*-
"""
PaddleOCR 推理模块（位于 drive 层，与 YOLO 推理 infer_yolo.py 同级）

设计要点:
- 默认从项目根目录下的 model/ocr 自动定位官方 det/rec 权重目录，显式传给 PaddleOCR，
  避免运行时联网下载模型（断网/内网也能跑）；
- 同时兼容 paddleocr 2.x 与 3.x（paddlex 重构版，构造参数与输出结构都不同）：
    * 2.x: det_model_dir / rec_model_dir / use_angle_cls / cls_model_dir / show_log
    * 3.x: text_detection_model_dir / text_recognition_model_dir / use_textline_orientation
           / use_doc_orientation_classify / use_doc_unwarping / ocr_version
- 方向分类(cls / textline orientation)默认关闭(不加载、不推理)，既避免无谓开销，
  也避免某些版本因 cls 缺失而触发联网下载；
- PaddleOCR 实例按配置缓存（全程只加载一次）；推理加 RLock 互斥，避免多线程抢占；
- paddleocr 在未安装时本模块仍可正常 import（使用时才 import）。
- ocr() 统一把结果预处理为 [["文字", [cx, cy], [width, height]], ...]，中心点与宽高取整像素坐标。
  width/height 是文字 bbox 的宽高，业务层可据此裁剪小图做二次 OCR，减少识别耗时。

典型用法（在 sub_function 业务模块里）:
    from drive import get_ocr, ocr
    results = ocr("src_image/xxx.png")        # 首次加载本地权重，之后复用
    for text, center, size in results:        # center=[cx,cy]，size=[w,h]
        print(text, center, size)
"""

import os
import threading
import importlib.metadata as _md
from pathlib import Path

# CPU 上默认启用 oneDNN(MKLDNN) 时，paddle 3.x 的 PIR 执行器对 PP-OCRv6 等模型会报
# "ConvertPirAttribute2RuntimeAttribute not support"(onednn_instruction.cc)；
# 在加载 PaddleOCR 前关闭默认 MKLDNN 可规避(仅影响算子融合优化，不影响识别精度)。
os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "0")

# 项目根目录 (drive/ 的上一级 = E:\codex_result)，用于定位 model/ocr 下的本地权重
_ROOT = Path(__file__).resolve().parents[1]
_MODEL_DIR = _ROOT / "model" / "ocr"

# 按配置缓存的 PaddleOCR 实例
_ocr_cache = {}
# 可重入锁：ocr() 内部会调用 get_ocr，需用 RLock 避免死锁
_ocr_lock = threading.RLock()


def _paddleocr_major():
    """返回已安装的 paddleocr 主版本号(int)，取不到时保守返回 2。"""
    try:
        v = _md.version("paddleocr")
        return int(str(v).split(".")[0])
    except Exception:
        return 2


def _find_model_dir(keyword):
    """在 model/ocr 下查找名称含 keyword('det' / 'rec') 的子目录。

    返回首个匹配目录的绝对路径(str)，找不到返回 None。
    """
    if not _MODEL_DIR.is_dir():
        return None
    cands = []
    for name in sorted(os.listdir(_MODEL_DIR)):
        p = _MODEL_DIR / name
        if p.is_dir() and keyword.lower() in name.lower():
            cands.append(str(p))
    return cands[0] if cands else None


def _validate_model_dir(tag, model_dir):
    """轻量校验本地权重目录至少含 inference.pdiparams 与模型结构文件。"""
    if model_dir is None:
        raise FileNotFoundError(
            f"未在 {_MODEL_DIR} 下找到名称含 '{tag}' 的权重目录，"
            f"请确认官方权重已解压到该目录。"
        )
    params = os.path.join(model_dir, "inference.pdiparams")
    if not os.path.exists(params):
        raise FileNotFoundError(
            f"权重目录 {model_dir} 缺少 inference.pdiparams，确认是否为完整解压后的推断模型。"
        )
    has_pdmodel = os.path.exists(os.path.join(model_dir, "inference.pdmodel"))
    has_json = os.path.exists(os.path.join(model_dir, "inference.json"))
    if not (has_pdmodel or has_json):
        raise FileNotFoundError(
            f"权重目录 {model_dir} 缺少 inference.pdmodel 或 inference.json，"
            f"无法加载模型结构。"
        )
    return model_dir


def _read_model_name(model_dir):
    """读取本地权重目录里声明的模型名(Global.model_name)，用于 paddleocr 3.x 精确匹配。

    优先解析 inference.yml/json；解析不到则用目录名去掉末尾 _infer 兜底。
    """
    for fn in ("inference.yml", "inference.yaml", "inference.json"):
        p = os.path.join(model_dir, fn)
        if not os.path.exists(p):
            continue
        try:
            import yaml
            with open(p, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            name = (cfg.get("Global") or {}).get("model_name")
            if name:
                return name
        except Exception:
            pass
    base = os.path.basename(model_dir)
    if base.endswith("_infer"):
        base = base[: -len("_infer")]
    return base


def get_ocr(lang="ch", use_angle_cls=False, use_gpu=None, show_log=False,
            det_model_dir=None, rec_model_dir=None, cls_model_dir=None,
            ocr_version=None, **kwargs):
    """获取(懒加载并缓存) PaddleOCR 实例，强制使用 model/ocr 下的本地权重(避免联网下载)。

    :param lang:        语言，默认 "ch"(中文)
    :param use_angle_cls: 是否启用方向分类(cls)；默认 False=不加载、不推理
    :param use_gpu:     None=自动(有 GPU 用 GPU)，True/False 强制
    :param show_log:    是否打印 paddle 日志（2.x 生效；默认关闭，避免面板刷屏）
    :param det_model_dir / rec_model_dir: 本地权重目录；None 时按名称(det/rec)在
                                          model/ocr 下自动定位，定位不到直接报错(不下载)
    :param ocr_version: 显式指定 ocr 版本(3.x 用于选择后处理)；None 时按 det 目录名推断
    :param kwargs:      透传给 PaddleOCR 的其它参数
    :return:            PaddleOCR 实例
    """
    # 强制使用 model/ocr 下的本地权重，避免联网下载(用户明确要求不用下载)
    det_model_dir = det_model_dir or _find_model_dir("det")
    rec_model_dir = rec_model_dir or _find_model_dir("rec")
    _validate_model_dir("det", det_model_dir)
    _validate_model_dir("rec", rec_model_dir)

    major = _paddleocr_major()

    if major >= 3:
        # ---- paddleocr 3.x (paddlex 重构版)，参数名与 2.x 完全不同 ----
        # 必须显式给出与本地目录一致的 model_name，否则 paddlex 会用 ocr_version
        # 默认的 medium 变体名，与 tiny 目录冲突而报 Model name mismatch。
        det_name = _read_model_name(det_model_dir)
        rec_name = _read_model_name(rec_model_dir)
        ocr_kwargs = dict(
            lang=lang,
            text_detection_model_name=det_name,
            text_detection_model_dir=det_model_dir,
            text_recognition_model_name=rec_name,
            text_recognition_model_dir=rec_model_dir,
            use_doc_orientation_classify=False,   # 关掉文档方向分类(避免额外下载/开销)
            use_doc_unwarping=False,               # 关掉文档矫正
            use_textline_orientation=False,        # 关掉文字行方向分类 = 不加载 cls
        )
        if ocr_version:
            ocr_kwargs["ocr_version"] = ocr_version
        if use_gpu is not None:
            ocr_kwargs["use_gpu"] = use_gpu
        ocr_kwargs.update(kwargs)
    else:
        # ---- paddleocr 2.x 经典 API ----
        if use_angle_cls and cls_model_dir is None:
            cls_model_dir = _find_model_dir("cls")
        elif not use_angle_cls:
            cls_model_dir = None
        ocr_kwargs = dict(
            use_angle_cls=use_angle_cls,
            lang=lang,
            show_log=show_log,
            det_model_dir=det_model_dir,
            rec_model_dir=rec_model_dir,
        )
        if use_angle_cls and cls_model_dir is not None:
            ocr_kwargs["cls_model_dir"] = cls_model_dir
        if use_gpu is not None:
            ocr_kwargs["use_gpu"] = use_gpu
        ocr_kwargs.update(kwargs)
        # 兼容不同 2.x 小版本：仅保留 PaddleOCR.__init__ 接受的参数
        import inspect as _inspect
        try:
            _params = _inspect.signature(PaddleOCR.__init__).parameters
            _valid = {n for n in _params if n != "self" and n != "kwargs"}
            ocr_kwargs = {k: v for k, v in ocr_kwargs.items() if k in _valid}
        except (ValueError, TypeError):
            pass

    key = (lang, use_angle_cls, use_gpu, det_model_dir, rec_model_dir, cls_model_dir, ocr_version)
    with _ocr_lock:
        if key not in _ocr_cache:
            from paddleocr import PaddleOCR
            _ocr_cache[key] = PaddleOCR(**ocr_kwargs)
        return _ocr_cache[key]


def _parse_raw(raw, major):
    """把 PaddleOCR 原始输出统一解析为 [["文字", [cx, cy], [width, height]], ...]。

    中心点(cx,cy)为 bbox 顶点均值取整；width/height 为 bbox 宽高取整，
    供业务层裁剪小图做二次 OCR 以减少识别耗时。

    注意：paddleocr 3.x 的 rec_polys / dt_polys 元素是 numpy 数组，不能用
    `poly or []` 做真值判断(会抛 ambiguous)，也不能用 isinstance(list/tuple) 过滤。
    """
    out = []
    if not raw:
        return out
    if major >= 3:
        # 3.x: list[dict]，每个 dict 含 rec_texts / rec_scores / rec_polys(或 dt_polys)
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if not isinstance(item, dict):
                continue
            texts = item.get("rec_texts") or []
            polys = item.get("rec_polys")
            if polys is None:
                polys = item.get("dt_polys") or []
            for text, poly in zip(texts, polys):
                if poly is None:
                    continue
                pts = []
                for p in poly:  # p 为 [x, y]（list/tuple/numpy 数组均可）
                    try:
                        if len(p) >= 2:
                            pts.append(p)
                    except TypeError:
                        continue
                if not pts:
                    continue
                xs = [float(p[0]) for p in pts]
                ys = [float(p[1]) for p in pts]
                cx = sum(xs) / len(xs)
                cy = sum(ys) / len(ys)
                w = max(xs) - min(xs)
                h = max(ys) - min(ys)
                out.append([text, [int(round(cx)), int(round(cy))],
                            [int(round(w)), int(round(h))]])
    else:
        # 2.x: [ [ [bbox, ('text', score)], ... ] ]
        for batch in raw:
            if not batch:
                continue
            for box, (text, score) in batch:
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                cx = sum(xs) / len(box)
                cy = sum(ys) / len(box)
                w = max(xs) - min(xs)
                h = max(ys) - min(ys)
                out.append([text, [int(round(cx)), int(round(cy))],
                            [int(round(w)), int(round(h))]])
    return out


def ocr(image, cls=False, lang="ch", use_angle_cls=None, use_gpu=None, ocr_version=None):
    """对 image 执行文字识别，返回 [["文字", [cx, cy], [width, height]], ...]。

    中心坐标(cx,cy)与宽高(width,height)均为整数像素，width/height 供业务层裁剪小图
    做二次 OCR 以减少识别耗时。

    :param image:   图片路径(str) 或 numpy 数组(BGR/RGB 均可)
    :param cls:     是否做方向分类(2.x 透传给 PaddleOCR.ocr；3.x 由 use_textline_orientation 控制)
    :param lang / use_angle_cls / use_gpu / ocr_version: 与 get_ocr 一致，用于选择/复用实例
    """
    major = _paddleocr_major()
    with _ocr_lock:
        # use_angle_cls 跟随 cls：不分类时引擎也不加载 cls 权重
        if use_angle_cls is None:
            use_angle_cls = cls
        engine = get_ocr(lang=lang, use_angle_cls=use_angle_cls, use_gpu=use_gpu,
                         ocr_version=ocr_version)
        if major >= 3:
            raw = engine.ocr(image)        # 3.x 接口不接受 cls 参数
        else:
            raw = engine.ocr(image, cls=cls)
    return _parse_raw(raw, major)


def release_ocr():
    """清空 PaddleOCR 缓存（程序退出或需换配置时调用）。"""
    with _ocr_lock:
        _ocr_cache.clear()


def list_cached_ocr():
    """返回当前已缓存的配置 key 列表。"""
    return list(_ocr_cache.keys())
