"""[Owner: Role B] PNG / JPEG 解码与 PDF 指定页 (page_index >= 1) 光栅化渲染。"""

from __future__ import annotations

from pathlib import Path
import numpy as np


def decode_material_page(path: Path, media_type: str, page_index: int) -> np.ndarray:
    """加载指定材料页为 BGR 图像矩阵；越界或损坏时抛出明确异常。"""
    raise NotImplementedError("TODO(Role B): 实现 PNG/JPG/PDF 解码")
