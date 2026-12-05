"""[Owner: Role B] PNG / JPEG 解码与 PDF 指定页 (page_index >= 1) 光栅化渲染。

统一返回 **RGB** uint8 数组 ``(H, W, 3)``，供 OCR 与几何检测共用。依赖按需惰性导入：

- 光栅图（``image/png`` / ``image/jpeg``）用 Pillow；
- PDF（``application/pdf``）用 pypdfium2。

任一层依赖缺失或文件损坏时抛出带原因的 ``RuntimeError``，由上层把该页降级为
``inferred_kind="unknown"`` + 空 panels，而不是让整个审核单元变成 ``error``。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def _require_pil():
    try:
        from PIL import Image  # noqa: PLC0415 - 惰性导入，避免无 Pillow 环境导入即崩
    except Exception as exc:  # noqa: BLE001 - 依赖缺失必须给出可读原因
        raise RuntimeError("Pillow 未安装，无法解码光栅图像") from exc
    return Image


def _load_raster(path: Path) -> np.ndarray:
    """PNG/JPEG -> RGB uint8 数组。"""
    Image = _require_pil()
    try:
        with Image.open(path) as image:
            # 统一到 RGB（去 alpha、去灰度通道歧义）
            rgb = image.convert("RGB")
            return np.asarray(rgb, dtype=np.uint8)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"材料文件不存在：{path}") from exc
    except Exception as exc:  # noqa: BLE001 - 损坏/格式不支持统一归为解码失败
        raise RuntimeError(f"无法解码光栅图像 {path.name}：{exc}") from exc


def _require_pdfium():
    try:
        import pypdfium2 as pdfium  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("pypdfium2 未安装，无法渲染 PDF 页面") from exc
    return pdfium


def _load_pdf(path: Path, page_index: int) -> np.ndarray:
    """PDF 的 page_index 页（1 起）-> RGB uint8 数组。"""
    pdfium = _require_pdfium()
    try:
        document = pdfium.PdfDocument(str(path))
        if page_index < 1 or page_index > len(document):
            raise RuntimeError(f"PDF 页码 {page_index} 越界（共 {len(document)} 页）：{path.name}")
        page = document[page_index - 1]  # pypdfium2 下标从 0 起
        bitmap = page.render(scale=2.0)  # 2x 缩放保证小字可读
        try:
            pil = bitmap.to_pil()
        finally:
            page.close()
        document.close()
        return np.asarray(pil.convert("RGB"), dtype=np.uint8)
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法渲染 PDF 页面 {path.name}#{page_index}：{exc}") from exc


def decode_material_page(path: Path, media_type: str, page_index: int) -> np.ndarray:
    """加载指定材料页为 RGB 图像矩阵；越界或损坏时抛出明确异常。

    ``media_type`` 只接受官方三值：``image/png``、``image/jpeg``、``application/pdf``。
    """
    media_type = (media_type or "").lower()
    if media_type in ("image/png", "image/jpeg"):
        return _load_raster(path)
    if media_type == "application/pdf":
        return _load_pdf(path, page_index)
    raise RuntimeError(f"不支持的媒体类型：{media_type!r}（仅支持 image/png、image/jpeg、application/pdf）")
