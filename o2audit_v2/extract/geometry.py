"""[Owner: Role B] 合成材料几何视觉检测。

只产出**看得见的结构**，不做任何规则结论：

- ``panels``       标签块 / 文件块 / 说明块（含 carrier 与 region_complete）
- ``occlusions``   斜纹纸贴 / 胶带 / 手 / 其它遮挡
- ``connections``  附签与载体之间的连接关系（to_kind 固定为 package 时给出）
- ``marks``        圆 / 三角 / 方 / 星 / 点 等几何标志（保留 RGB 颜色判断）

OpenCV 按需惰性导入；未安装时退化为“单面板 + 空遮挡/连线/标志”，绝不凭空捏造
坐标。检测不到的东西一律返回 ``[]`` / ``unknown``，由上层（A 侧算子）转成 ambiguous。
"""

from __future__ import annotations

import numpy as np

#: 面板占整图面积的下限（低于它视为噪声，不做成 panel）。
_MIN_PANEL_AREA = 0.005


def _cv2():
    try:
        import cv2  # noqa: PLC0415 - 惰性导入
    except Exception:  # noqa: BLE001
        return None
    return cv2


def _is_grayscale(image: np.ndarray) -> bool:
    """整图是否黑白（三通道完全相等）。R028 要求黑白照片颜色填 null。"""
    if image.ndim != 3 or image.shape[2] < 3:
        return True
    b, g, r = image[..., 0], image[..., 1], image[..., 2]
    return bool(np.all((b == g) & (g == r)))


def _bbox(points: list[list[float]], width: int, height: int) -> list[float]:
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    x1, x2 = min(xs) / width, max(xs) / width
    y1, y2 = min(ys) / height, max(ys) / height
    x1, x2 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))
    y1, y2 = max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))
    if x2 <= x1:
        x2 = min(1.0, x1 + 0.001)
    if y2 <= y1:
        y2 = min(1.0, y1 + 0.001)
    return [round(x1, 6), round(y1, 6), round(x2, 6), round(y2, 6)]


def _area(box: list[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _overlap(a: list[float], b: list[float]) -> float:
    """两框交叠面积比（0—1），用于判断“文本行属于哪个面板”。"""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    smaller = min(_area(a), _area(b))
    return inter / smaller if smaller > 0 else 0.0


def _touches_border(box: list[float], tol: float = 0.005) -> bool:
    return box[0] <= tol or box[1] <= tol or box[2] >= 1.0 - tol or box[3] >= 1.0 - tol


# --------------------------------------------------------------------------- #
# 面板检测
# --------------------------------------------------------------------------- #


def _text_bbox(ocr_lines: list[dict]) -> list[float] | None:
    boxes = [line.get("bbox") for line in ocr_lines if line.get("bbox")]
    if not boxes:
        return None
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def _panel_from_box(box: list[float], panel_id: str, kind: str) -> dict:
    return {
        "panel_id": panel_id,
        "kind": kind,
        "bbox": box,
        "voided": False,
        "region_complete": not _touches_border(box),
        "carrier": {"type": "unknown", "connection_visible": None},
    }


def _detect_rectangles(cv2, image: np.ndarray) -> list[list[float]]:
    """用轮廓近似找出候选矩形标签/文件块，返回整图坐标（像素）四点列表。"""
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15
    )
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects: list[list[float]] = []
    image_area = max(1, height * width)
    for contour in contours:
        area = cv2.contourArea(contour)
        if area / image_area < _MIN_PANEL_AREA:
            continue
        epsilon = 0.02 * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)
        if len(approx) < 4 or len(approx) > 6:
            continue
        x, y, w, h = cv2.boundingRect(approx)
        # 排除接近整图的“外框”，只保留真正的标签/文件块
        if w / width > 0.9 and h / height > 0.9:
            continue
        rects.append(_bbox([[x, y], [x + w, y + h]], width, height))
    return _merge_overlaps(rects)


def _merge_overlaps(boxes: list[list[float]], iou: float = 0.5) -> list[list[float]]:
    merged: list[list[float]] = []
    for box in sorted(boxes, key=lambda b: (b[1], b[0])):
        hit = False
        for index, existing in enumerate(merged):
            if _overlap(box, existing) > iou:
                x1 = min(box[0], existing[0])
                y1 = min(box[1], existing[1])
                x2 = max(box[2], existing[2])
                y2 = max(box[3], existing[3])
                merged[index] = [x1, y1, x2, y2]
                hit = True
                break
        if not hit:
            merged.append(box)
    return merged


def _cluster_lines_into_panels(ocr_lines: list[dict]) -> list[dict]:
    """无 OpenCV 或未检出矩形时的兜底：把整页文字聚成单个面板。"""
    box = _text_bbox(ocr_lines) or [0.02, 0.02, 0.98, 0.98]
    return [_panel_from_box(box, "panel-1", "other")]


def _assign_carrier(cv2, image: np.ndarray, panel: dict) -> None:
    """按几何判断 carrier：贴在主体上 -> printed；分离块 + 可见连接线 -> tag。

    无法确认时保持 ``unknown``（不猜），让 A 侧算子转 ambiguous。
    """
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    thresh = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return
    body = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(body)
    body_box = _bbox([[x, y], [x + w, y + h]], width, height)
    panel_box = panel["bbox"]

    # 面板基本落在主体内部，或主体（印制标签区）落在面板内部 => 印制/粘贴在包装上。
    # “主体”是最大轮廓，可能是包装本身，也可能是包装面上的印制标签区，两种都算 printed。
    # 但印制标签区须显著小于面板（<50%），否则主体其实是包装本体（附签场景）而非标签。
    body_in_panel = _overlap(body_box, panel_box) > 0.7 and _area(body_box) < _area(panel_box) * 0.5
    panel_in_body = _overlap(panel_box, body_box) > 0.7 and _area(panel_box) < _area(body_box) * 0.95
    if body_in_panel or panel_in_body:
        panel["carrier"] = {"type": "printed", "connection_visible": None}
        return

    # 面板是分离的小块 => 可能是附签；用直线检测找“连接件”。
    lines = cv2.HoughLinesP(
        cv2.Canny(gray, 50, 150), 1, np.pi / 180, threshold=60, minLineLength=int(width * 0.03), maxLineGap=8
    )
    connected = None
    if lines is not None:
        for line in np.asarray(lines).reshape(-1, 4):
            x1, y1, x2, y2 = [float(v) for v in line]
            seg = [x1 / width, y1 / height, x2 / width, y2 / height]
            # 连接线一端落在面板附近、另一端落在主体附近
            if _segment_touches(seg, panel_box) and _segment_touches(seg, body_box):
                connected = True
                break
    panel["carrier"] = {"type": "tag" if connected is True else "unknown", "connection_visible": connected}


def _segment_touches(seg: list[float], box: list[float], tol: float = 0.02) -> bool:
    x1, y1, x2, y2 = seg
    # 线段上取若干采样点，任一落在 box 邻域内即视为接触
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        px = x1 + (x2 - x1) * t
        py = y1 + (y2 - y1) * t
        if box[0] - tol <= px <= box[2] + tol and box[1] - tol <= py <= box[3] + tol:
            return True
    return False


def _detect_panels(image: np.ndarray, ocr_lines: list[dict], kind_hint: str) -> list[dict]:
    cv2 = _cv2()
    rects = _detect_rectangles(cv2, image) if cv2 is not None else []
    panels: list[dict] = []
    if rects:
        for index, box in enumerate(sorted(rects, key=lambda b: (b[1], b[0])), 1):
            panel = _panel_from_box(box, f"panel-{index}", kind_hint)
            if cv2 is not None:
                _assign_carrier(cv2, image, panel)
            panels.append(panel)
        # 有文字但不在任何矩形内的行，挂到一个“文字区”面板，避免字段丢失。
        # 但若该文字区与已有矩形面板高度重叠（页眉/页脚装饰撑大了包围盒），不另建面板，
        # 否则同一内容会被拆成“空矩形面板 + 文字面板”，字段被抢到后者导致误判缺失。
        loose = [line for line in ocr_lines if not any(_overlap(line["bbox"], p["bbox"]) > 0.3 for p in panels)]
        if loose:
            box = _text_bbox(loose)
            if not any(_overlap(box, p["bbox"]) > 0.5 for p in panels):
                panels.append(_panel_from_box(box, f"panel-{len(panels) + 1}", kind_hint))
    else:
        panels = _cluster_lines_into_panels(ocr_lines)
        for panel in panels:
            panel["kind"] = kind_hint
            if cv2 is not None:
                _assign_carrier(cv2, image, panel)
    return panels


# --------------------------------------------------------------------------- #
# 遮挡检测
# --------------------------------------------------------------------------- #


def _detect_occlusions(image: np.ndarray, panels: list[dict]) -> list[dict]:
    """斜纹纸贴（对角条纹）检测；其余遮挡类型暂不臆测，返回空。"""
    cv2 = _cv2()
    if cv2 is None or not panels:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 80, 200)
    occlusions: list[dict] = []
    for index, panel in enumerate(panels, 1):
        box = panel["bbox"]
        h, w = image.shape[:2]
        x1, y1 = int(box[0] * w), int(box[1] * h)
        x2, y2 = int(box[2] * w), int(box[3] * h)
        region = edges[y1:y2, x1:x2]
        if region.size == 0:
            continue
        # 斜纹贴：两条对角线方向的高频边缘占比高（粗判，检出才报，检不出不报）
        diag = cv2.HoughLinesP(
            region, 1, np.pi / 4, threshold=40, minLineLength=int(min(region.shape) * 0.4), maxLineGap=10
        )
        if diag is not None and len(diag) >= 3:
            occlusions.append(
                {
                    "occlusion_id": f"o{index}",
                    "bbox": box,
                    "kind": "stripe_sticker",
                    "covers_field": None,
                }
            )
    return occlusions


# --------------------------------------------------------------------------- #
# 连接检测（附签 -> 包装）
# --------------------------------------------------------------------------- #


def _detect_connections(image: np.ndarray, panels: list[dict]) -> list[dict]:
    cv2 = _cv2()
    if cv2 is None or not panels:
        return []
    connections: list[dict] = []
    tags = [p for p in panels if (p.get("carrier") or {}).get("type") == "tag"]
    for tag in tags:
        if (tag.get("carrier") or {}).get("connection_visible") is True:
            connections.append(
                {
                    "from_panel": tag["panel_id"],
                    "to_kind": "package",
                    "bbox": tag["bbox"],
                }
            )
    return connections


# --------------------------------------------------------------------------- #
# 图形标志检测
# --------------------------------------------------------------------------- #


def _classify_color(cv2, image: np.ndarray, box: list[float]) -> str | None:
    """取样 bbox 中心邻域的平均颜色；黑白图为 None（R028 需区分“无色”与“不可辨色”）。"""
    if _is_grayscale(image):
        return None
    h, w = image.shape[:2]
    x1, y1 = int(box[0] * w), int(box[1] * h)
    x2, y2 = max(x1 + 1, int(box[2] * w)), max(y1 + 1, int(box[3] * h))
    patch = image[y1:y2, x1:x2]
    if patch.size == 0:
        return "unknown"
    b, g, r = patch[..., 0].mean(), patch[..., 1].mean(), patch[..., 2].mean()
    # 用 HSV 判主色，避免简单阈值对光照敏感
    hsv = cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_RGB2HSV)[0, 0]
    hue, sat, val = float(hsv[0]), float(hsv[1]), float(hsv[2])
    if sat < 40:
        return "black" if val < 120 else "unknown"
    if val < 40:
        return "black"
    if hue < 15 or hue >= 165:
        return "red"
    if 15 <= hue < 35:
        return "yellow"
    if 90 <= hue < 140:
        return "blue"
    return "unknown"


def _detect_marks(image: np.ndarray, ocr_lines: list[dict]) -> list[dict]:
    cv2 = _cv2()
    if cv2 is None:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    thresh = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    contours, _ = cv2.findContours(thresh, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    height, width = image.shape[:2]
    image_area = max(1.0, float(height * width))

    marks: list[dict] = []
    seen = 0
    for contour in contours:
        area = cv2.contourArea(contour)
        if area / image_area < 0.0002 or area / image_area > 0.05:
            continue
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        circularity = 4 * np.pi * area / (perimeter * perimeter)
        epsilon = 0.03 * perimeter
        approx = cv2.approxPolyDP(contour, epsilon, True)
        n = len(approx)

        shape = None
        if circularity > 0.75:
            shape = "circle"
        elif 8 <= n <= 12:
            shape = "star"
        elif n == 3:
            shape = "triangle"
        elif n == 4:
            x, y, w, h = cv2.boundingRect(approx)
            shape = "square" if 0.8 <= w / max(1, h) <= 1.25 else None

        if shape is None:
            continue

        x, y, w, h = cv2.boundingRect(contour)
        box = _bbox([[x, y], [x + w, y + h]], width, height)

        # 空心/实心：轮廓内部亮度接近背景 => 空心（outline_only=True）
        mask = np.zeros(gray.shape, dtype=np.uint8)
        cv2.drawContours(mask, [contour], -1, 255, -1)
        interior = gray[mask > 0]
        if interior.size == 0:
            continue
        fill_ratio = float((interior < 128).mean())
        outline_only = fill_ratio < 0.35

        # 圆内是否含文字：看 OCR 行中心是否落在该标志框内
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        inner_text = None
        if ocr_lines:
            inner_text = any(
                box[0] <= (l["bbox"][0] + l["bbox"][2]) / 2 <= box[2]
                and box[1] <= (l["bbox"][1] + l["bbox"][3]) / 2 <= box[3]
                for l in ocr_lines
            )

        seen += 1
        marks.append(
            {
                "shape": shape,
                "bbox": box,
                "count": 1,
                "outline_only": outline_only,
                "inner_text": inner_text,
                "color": _classify_color(cv2, image, box),
            }
        )
    return marks


# --------------------------------------------------------------------------- #
# 总入口
# --------------------------------------------------------------------------- #


def detect_visual_geometry(image: np.ndarray, ocr_lines: list[dict], kind_hint: str = "other") -> dict:
    """从图像提取面板框、遮挡区、附签连接线及几何颜色标志。"""
    panels = _detect_panels(image, ocr_lines, kind_hint)
    occlusions = _detect_occlusions(image, panels)
    connections = _detect_connections(image, panels)
    marks = _detect_marks(image, ocr_lines)
    return {
        "panels": panels,
        "occlusions": occlusions,
        "connections": connections,
        "marks": marks,
    }
