"""[Owner: Role B] R050 组件×型号二维网格矩阵检测。

只还原**表格结构**（行列身份 + 每格状态），不做“配对是否正确”的结论 —— 那是
A 侧 ``component_pairs`` 算子的职责。行列身份必须来自表头 OCR（行标题 ``T1``、
列标题 ``P470``），不能按点阵坐标顺序编号；表头读不出则整体返回 ``None``（诚实
降级为“没有可识别的组件表”，而不是编造 identity）。

格子三态：

- ``present``    黑点 / 实心标记（该组件对应此型号）
- ``absent``     空白
- ``unreadable`` 斜纹遮挡 / 无法辨认

OpenCV 不可用时返回 ``None``。
"""

from __future__ import annotations

import numpy as np


def _cv2():
    try:
        import cv2  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    return cv2


def _detect_grid_lines(cv2, gray: np.ndarray) -> tuple[list[int], list[int]]:
    """返回横向线 y 坐标与纵向线 x 坐标（像素，已聚类去重）。"""
    edges = cv2.Canny(gray, 50, 150)
    height, width = gray.shape[:2]
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=60, minLineLength=int(min(height, width) * 0.2), maxLineGap=12)
    if lines is None:
        return [], []
    horizontal: list[int] = []
    vertical: list[int] = []
    for line in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = [int(v) for v in line]
        if abs(y1 - y2) <= 5:
            horizontal.append((y1 + y2) // 2)
        elif abs(x1 - x2) <= 5:
            vertical.append((x1 + x2) // 2)
    return _cluster_1d(horizontal, gap=max(8, height // 100)), _cluster_1d(vertical, gap=max(8, width // 100))


def _cluster_1d(values: list[int], gap: int) -> list[int]:
    if not values:
        return []
    values = sorted(set(values))
    clusters: list[list[int]] = []
    for value in values:
        if clusters and value - clusters[-1][-1] <= gap:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return [int(np.mean(c)) for c in clusters]


def _state_of_cell(cv2, gray: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> str:
    """按像素纹理判三态：黑点 -> present，空白 -> absent，斜纹 -> unreadable。"""
    region = gray[y1:y2, x1:x2]
    if region.size == 0:
        return "absent"
    dark_ratio = float((region < 128).mean())
    if dark_ratio > 0.08:
        return "present"
    if _has_diagonal_stripes(cv2, region):
        return "unreadable"
    return "absent"


def _has_diagonal_stripes(cv2, region: np.ndarray) -> bool:
    """斜纹贴/遮挡：两个对角方向都有成组短线段。"""
    if region.shape[0] < 12 or region.shape[1] < 12:
        return False
    edges = cv2.Canny(region, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 4, threshold=30, minLineLength=int(min(region.shape) * 0.3), maxLineGap=6)
    if lines is None:
        return False
    diag = [l for l in np.asarray(lines).reshape(-1, 4) if abs(abs(l[0] - l[2]) - abs(l[1] - l[3])) < max(region.shape) * 0.35]
    return len(diag) >= 3


def _header_map(ocr_lines: list[dict], index: int, axis: str) -> dict[float, str]:
    """把表头 OCR 行按“中心坐标 -> 文本”映射，供行列身份绑定。"""
    mapping: dict[float, str] = {}
    for line in ocr_lines:
        text = str(line.get("text") or "").strip()
        if not text:
            continue
        box = line.get("bbox")
        if not box:
            continue
        center = (box[1] + box[3]) / 2 if axis == "y" else (box[0] + box[2]) / 2
        mapping[center] = text
    return mapping


def _bind_headers(lines: list[int], header_map: dict[float, str], axis: str) -> list[str]:
    """把每条网格线的位置绑到最近的表头文本；绑不上则用 None 占位。"""
    identity: list[str] = []
    for value in lines:
        if not header_map:
            identity.append("")
            continue
        center = min(header_map, key=lambda c: abs(c - value))
        identity.append(header_map[center])
    return identity


def detect_component_matrix(image: np.ndarray, ocr_lines: list[dict], panels: list[dict]) -> dict | None:
    """若页面包含组件对应矩阵，提取行列标题与每个单元格状态及归一化坐标。"""
    cv2 = _cv2()
    if cv2 is None or image.ndim != 3 or image.shape[2] < 3:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape[:2]
    y_lines, x_lines = _detect_grid_lines(cv2, gray)
    if len(y_lines) < 3 or len(x_lines) < 3:  # 至少要有表头 + 两行/两列数据
        return None

    # 只保留表格内部网格线：去掉最外圈边界，行/列按坐标升序
    inner_rows = sorted(y_lines)
    inner_cols = sorted(x_lines)

    # 行标题在表格左侧、列标题在表格上方
    left_header = _header_map(
        [l for l in ocr_lines if l.get("bbox") and l["bbox"][2] <= inner_cols[0] / width + 0.02],
        0, "y",
    )
    top_header = _header_map(
        [l for l in ocr_lines if l.get("bbox") and l["bbox"][3] <= inner_rows[0] / height + 0.02],
        0, "x",
    )
    row_ids = _bind_headers(inner_rows, left_header, "y")
    col_ids = _bind_headers(inner_cols, top_header, "x")
    # 行列身份必须来自表头 OCR；表头缺失即放弃（不按顺序编号）。
    if not any(row_ids) or not any(col_ids):
        return None

    cells: list[dict] = []
    for ri in range(len(inner_rows) - 1):
        for ci in range(len(inner_cols) - 1):
            y1, y2 = inner_rows[ri], inner_rows[ri + 1]
            x1, x2 = inner_cols[ci], inner_cols[ci + 1]
            state = _state_of_cell(cv2, gray, x1, y1, x2, y2)
            cells.append(
                {
                    "row_id": row_ids[ri],
                    "col_id": col_ids[ci],
                    "state": state,
                    "bbox": [
                        round(x1 / width, 6),
                        round(y1 / height, 6),
                        round(x2 / width, 6),
                        round(y2 / height, 6),
                    ],
                }
            )

    return {
        "row_ids": [rid for rid in row_ids[:-1]],
        "col_ids": [cid for cid in col_ids[:-1]],
        "cells": cells,
    }
