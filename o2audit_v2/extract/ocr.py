"""[Owner: Role B] 本地中文 OCR 识别与增强复读 (retry_ocr) 封装。

优先使用 ``rapidocr_onnxruntime``（本地、确定性、无网络）。引擎按需惰性构造并缓存；
未安装或初始化失败时，本模块**不抛异常**，返回空列表 —— 上层把整页当作“文字不可读”
处理（A 侧算子转 ambiguous），而不是让单据变成 ``execution_status="error"``。

输出行结构（已归一化到整图 0—1 坐标）：

.. code-block:: python

    {
        "line_id": "l1",
        "text": "型号：EDU-753",
        "bbox": [x1, y1, x2, y2],   # x1<x2、y1<y2
        "score": 0.98,
        "status": "value",          # value | unreadable
    }
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

#: 低于该置信度视为“不可读”，交由上层按 unreadable 处理，不靠阈值硬猜内容。
LOW_CONFIDENCE = 0.5

_ENGINE = None
_ENGINE_ERROR: str | None = None


def _discover_models_dir() -> Path | None:
    env_dir = os.environ.get("O2_MODELS_DIR", "").strip()
    candidates = [
        Path(env_dir) if env_dir else None,
        Path(__file__).resolve().parents[2] / "runtime" / "models",
        Path(__file__).resolve().parents[3] / "shein-o2-audit" / "runtime" / "models",
    ]
    for cand in candidates:
        if cand is not None and cand.is_dir():
            return cand.resolve()
    return None


def _get_engine():
    """惰性构造并缓存 RapidOCR 引擎（兼容 rapidocr v3 与 rapidocr_onnxruntime）；失败只记录一次原因。"""
    global _ENGINE, _ENGINE_ERROR
    if _ENGINE is not None:
        return _ENGINE
    if _ENGINE_ERROR is not None:
        return None
    try:
        from rapidocr import RapidOCR  # noqa: PLC0415

        params: dict = {
            "Global.use_cls": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
        models_dir = _discover_models_dir()
        if models_dir is not None:
            params["Global.model_root_dir"] = str(models_dir)
            det = models_dir / "PP-OCRv6_det_small.onnx"
            rec = models_dir / "PP-OCRv6_rec_small.onnx"
            if det.is_file():
                params["Det.model_path"] = str(det)
            if rec.is_file():
                params["Rec.model_path"] = str(rec)
        _ENGINE = RapidOCR(params=params)
        return _ENGINE
    except Exception:
        pass
    try:
        from rapidocr_onnxruntime import RapidOCR as LegacyRapidOCR  # noqa: PLC0415

        _ENGINE = LegacyRapidOCR()
    except Exception as exc:  # noqa: BLE001
        _ENGINE_ERROR = f"RapidOCR 初始化失败：{exc}"
        return None
    return _ENGINE


def _run_engine(engine, image: np.ndarray) -> list:
    """兼容新版 RapidOCROutput 对象与旧版 (raw_result, elapse) 元组。"""
    out = engine(image)
    if out is None:
        return []
    if hasattr(out, "txts") and hasattr(out, "boxes") and hasattr(out, "scores"):
        if out.txts is None:
            return []
        return list(zip(out.boxes, out.txts, out.scores))
    if isinstance(out, tuple) and len(out) >= 1:
        return out[0] or []
    return list(out) if isinstance(out, list) else []


def _normalize_box(points: list[list[float]], height: int, width: int) -> list[float]:
    """四点框 -> 轴对齐归一化 bbox [x1, y1, x2, y2]，越界裁剪到 [0, 1]。"""
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    if width > 0:
        x1, x2 = x1 / width, x2 / width
    if height > 0:
        y1, y2 = y1 / height, y2 / height
    x1, x2 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))
    y1, y2 = max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))
    if x2 <= x1:
        x2 = min(1.0, x1 + 0.001)
    if y2 <= y1:
        y2 = min(1.0, y1 + 0.001)
    return [round(x1, 6), round(y1, 6), round(x2, 6), round(y2, 6)]


def _to_rows(raw_result, height: int, width: int) -> list[dict]:
    """把 RapidOCR 原始结果 (result, _) 转成行结构，按 y 再按 x 排序。"""
    rows: list[dict] = []
    for index, item in enumerate(raw_result or []):
        # RapidOCR 每项形如 [四点框, text, score]
        try:
            box, text, score = item[0], item[1], float(item[2])
        except (TypeError, IndexError, ValueError):
            continue
        text = str(text or "").strip()
        if not text:
            continue
        bbox = _normalize_box(box, height, width)
        status = "value" if score >= LOW_CONFIDENCE else "unreadable"
        rows.append(
            {
                "line_id": f"l{index + 1}",
                "text": text,
                "bbox": bbox,
                "score": round(score, 4),
                "status": status,
            }
        )
    rows.sort(key=lambda r: (r["bbox"][1], r["bbox"][0]))
    return rows


def _preprocess_for_retry(image: np.ndarray) -> np.ndarray:
    """增强复读用：逐通道百分位对比度拉伸（保留 RGB，不做灰度，避免丢颜色信息）。"""
    if image.ndim != 3 or image.size == 0:
        return image
    out = image.astype(np.float32)
    for channel in range(image.shape[2]):
        ch = image[..., channel].astype(np.float32)
        low, high = np.percentile(ch, 2), np.percentile(ch, 98)
        if high - low > 1e-6:
            out[..., channel] = np.clip((ch - low) / (high - low) * 255.0, 0.0, 255.0)
    return out.astype(np.uint8)


def extract_ocr_lines(image: np.ndarray, *, retry_ocr: bool = False) -> list[dict]:
    """返回归一化行坐标、识别文本与置信度列表。

    引擎不可用返回 ``[]``（上层按“文字不可读”降级）；``retry_ocr=True`` 时对低置信
    页面做一次对比度增强复读，并用复读结果替换原低置信行。
    """
    engine = _get_engine()
    if engine is None:
        return []
    height, width = image.shape[:2]
    if height <= 0 or width <= 0:
        return []

    try:
        raw_result = _run_engine(engine, image)
    except Exception:  # noqa: BLE001 - 引擎运行时失败同样降级，不炸整单
        return []

    rows = _to_rows(raw_result, height, width)
    if not retry_ocr:
        return rows

    low = [row for row in rows if row["status"] == "unreadable"]
    if not low:
        return rows

    try:
        enhanced = _preprocess_for_retry(image)
        raw_retry = _run_engine(engine, enhanced)
        retry_rows = _to_rows(raw_retry, height, width)
    except Exception:  # noqa: BLE001
        return rows

    # 复读结果按“同一阅读位置”替换原低置信行；位置用行中心点最近邻匹配。
    def center(row):
        return ((row["bbox"][0] + row["bbox"][2]) / 2, (row["bbox"][1] + row["bbox"][3]) / 2)

    for row in rows:
        if row["status"] != "unreadable":
            continue
        cx, cy = center(row)
        best = None
        best_dist = 0.02  # 距离阈值：超过则视为不在同一位置，不复读覆盖
        for candidate in retry_rows:
            rcx, rcy = center(candidate)
            dist = (rcx - cx) ** 2 + (rcy - cy) ** 2
            if dist < best_dist:
                best_dist = dist
                best = candidate
        if best is not None:
            row["text"] = best["text"]
            row["score"] = best["score"]
            row["status"] = best["status"]

    rows.sort(key=lambda r: (r["bbox"][1], r["bbox"][0]))
    return rows
