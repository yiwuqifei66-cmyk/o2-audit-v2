"""[Owner: Role B] 将底层 OCR 与几何检测组装为符合 contracts/facts.schema.json 的 PageFacts。"""

from __future__ import annotations

from pathlib import Path


def extract_page_facts(material: dict, material_context: dict, data_root: Path, *, retry_ocr: bool = False) -> dict:
    """提取单页客观事实（剥离页眉随机档案号噪声，绑定当前任务 material_id）。"""
    raise NotImplementedError("TODO(Role B): 组装并校验 PageFacts")
