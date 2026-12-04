"""[Owner: Role B] 本地中文 OCR 识别与增强复读 (retry_ocr) 封装。"""

from __future__ import annotations

import numpy as np


def extract_ocr_lines(image: np.ndarray, *, retry_ocr: bool = False) -> list[dict]:
    """返回归一化行坐标 [x1, y1, x2, y2]、识别文本与置信度列表。"""
    raise NotImplementedError("TODO(Role B): 实现 OCR 行提取与增强复读")
