"""[Owner: Role B] 真实图 → facts 的快照测试。

只断言“组装出来的是合法 PageFacts + 透传无误”，**不硬断言像素/OCR 文本**（图会变、
OCR 模型会换）。公开集资源目录不存在或没有图片时跳过；即使 RapidOCR/OpenCV 未安装，
抽取也应降级产出合法事实（空行/单面板），本测试照常通过。
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from o2audit_v2.facts.builder import extract_page_facts
from o2audit_v2.facts.schema import is_valid_page_facts

REPO_ROOT = Path(__file__).resolve().parents[2]

def _env_path(name: str) -> str | None:
    return os.environ.get(name) or None


def _package_assets() -> Path | None:
    package_root = _env_path("O2_PACKAGE_ROOT")
    if package_root:
        return Path(package_root) / "03_公开开发集" / "inputs" / "assets"
    return None


_ASSET_CANDIDATES = (
    _env_path("O2_PUBLIC_ASSETS"),
    _package_assets(),
    REPO_ROOT.parents[1] / "O2_AI商品审核官_资料包" / "03_公开开发集" / "inputs" / "assets",
)


def _find_assets_dir() -> Path | None:
    for candidate in _ASSET_CANDIDATES:
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return None


def _image_files(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )[:3]


class SnapshotExtractTest(unittest.TestCase):
    def test_extract_real_images_produces_valid_facts(self):
        assets = _find_assets_dir()
        if assets is None:
            self.skipTest("未找到 03_公开开发集/inputs/assets，跳过真实图快照")
        images = _image_files(assets)
        if not images:
            self.skipTest("assets 目录下没有 png/jpg，跳过真实图快照")

        for index, image_path in enumerate(images, 1):
            material = {
                "material_id": f"snapshot-{index}",
                "role": "package_photos",
                "relative_path": str(image_path.relative_to(assets)),
                "media_type": "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg",
                "page_index": 1,
            }
            facts = extract_page_facts(material, {}, assets)
            self.assertTrue(is_valid_page_facts(facts), f"{image_path.name} 产出非法 PageFacts")
            self.assertEqual(facts["material_id"], material["material_id"])
            self.assertEqual(facts["page_index"], 1)
            self.assertGreaterEqual(facts["width"], 1)
            self.assertGreaterEqual(facts["height"], 1)


if __name__ == "__main__":
    unittest.main()
