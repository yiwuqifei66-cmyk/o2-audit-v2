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
import re


def _cv2():
    try:
        import cv2  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    return cv2


def _detect_grid_lines(cv2, gray: np.ndarray) -> tuple[list[int], list[int]]:
    """返回横向线 y 坐标与纵向线 x 坐标（像素，已聚类去重）。"""
    height, width = gray.shape[:2]
    if hasattr(cv2, 'morphologyEx'):
        binary = np.uint8(gray < 160) * 255
        horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((1, max(20, width // 12)), np.uint8))
        vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((max(20, height // 12), 1), np.uint8))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(horizontal | vertical)
        candidates = []
        for index in range(1, count):
            x, y, w, h, area = stats[index]
            if w < width * 0.15 or h < height * 0.15:
                continue
            region = labels[y:y+h, x:x+w] == index
            ys = _cluster_1d((np.flatnonzero((horizontal[y:y+h, x:x+w] * region > 0).sum(axis=1) > w * 0.7) + y).tolist(), 5)
            xs = _cluster_1d((np.flatnonzero((vertical[y:y+h, x:x+w] * region > 0).sum(axis=0) > h * 0.7) + x).tolist(), 5)
            if len(ys) >= 3 and len(xs) >= 3:
                candidates.append((len(xs) * len(ys), ys, xs))
        if candidates:
            _, ys, xs = max(candidates)
            return ys, xs
    edges = cv2.Canny(gray, 50, 150)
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
        return "unreadable"
    dark_ratio = float((region < 128).mean())
    # A broad gray/hatched patch is not a blank cell or a compact solid dot.
    if float((region < 225).mean()) > 0.4 or _has_diagonal_stripes(cv2, region):
        return "unreadable"
    if dark_ratio > 0.002:
        return "present"
    return "absent"


def _has_diagonal_stripes(cv2, region: np.ndarray) -> bool:
    """斜纹贴/遮挡：两个对角方向都有成组短线段。"""
    if region.shape[0] < 12 or region.shape[1] < 12:
        return False
    edges = cv2.Canny(region, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 4, threshold=30, minLineLength=int(min(region.shape) * 0.3), maxLineGap=6)
    if lines is None:
        return False
    diag = [l for l in np.asarray(lines).reshape(-1, 4)
            if abs(l[0] - l[2]) > 8 and abs(l[1] - l[3]) > 8
            and 0.5 < abs(l[0] - l[2]) / abs(l[1] - l[3]) < 2]
    return len(diag) >= 3


def _bind_headers(boundaries: list[int], lines: list[dict], axis: int, scale: int) -> list[str]:
    """Bind each interval to one aligned OCR identity, never to a guessed index."""
    identities = []
    for low, high in zip(boundaries, boundaries[1:]):
        candidates = [line for line in lines
                      if low < (line['bbox'][axis] + line['bbox'][axis + 2]) * scale / 2 < high]
        if len(candidates) != 1:
            return []
        identities.append(candidates[0]['text'].strip())
    return identities if len(set(identities)) == len(identities) else []


def detect_component_matrix(image: np.ndarray, ocr_lines: list[dict], panels: list[dict]) -> dict | None:
    """Extract identities from aligned headers and states from grid interiors."""
    cv2 = _cv2()
    if cv2 is None or image.ndim != 3 or image.shape[2] < 3:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    ys, xs = _detect_grid_lines(cv2, gray)
    if len(ys) < 3 or len(xs) < 3:
        return None
    tokens = [line for line in ocr_lines if line.get('bbox')
              and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', line.get('text', '').strip())]
    left = [line for line in tokens if 0 <= xs[0] / width - line['bbox'][2] <= 0.15]
    top = [line for line in tokens if 0 <= ys[0] / height - line['bbox'][3] <= 0.08]
    rows = _bind_headers(ys, left, 1, height)
    cols = _bind_headers(xs, top, 0, width)
    if not rows or not cols:
        return None
    cells = []
    for ri, (y1, y2) in enumerate(zip(ys, ys[1:])):
        for ci, (x1, x2) in enumerate(zip(xs, xs[1:])):
            margin = max(4, int(min(x2 - x1, y2 - y1) * 0.04))
            state = _state_of_cell(cv2, gray, x1 + margin, y1 + margin, x2 - margin, y2 - margin)
            cells.append({'row_id': rows[ri], 'col_id': cols[ci], 'state': state,
                          'bbox': [round(x1 / width, 6), round(y1 / height, 6),
                                   round(x2 / width, 6), round(y2 / height, 6)]})
    return {'row_ids': rows, 'col_ids': cols, 'cells': cells}
