"""[Owner: Role B] facts/builder.py 端到端测试：合成图 → PageFacts 的组装与透传。

不依赖 RapidOCR / OpenCV（两者缺失时 OCR 返回空、几何退化为单面板）。为避免测试在受限
沙箱里写临时文件，``decode_material_page`` 用内存数组打桩；真实解码路径（缺失文件 /
不支持的媒体类型）单独用 ``loader.decode_material_page`` 直接断言（只读，不写盘）。
真实图的快照另见 test_extract_snapshot.py（无图则跳过）。
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from o2audit_v2.extract import loader
from o2audit_v2.facts.builder import extract_page_facts
from o2audit_v2.facts.schema import is_valid_page_facts

_FAKE_IMAGE = np.zeros((200, 320, 3), dtype=np.uint8)


def _material(**overrides):
    material = {
        "material_id": "m-package-1",
        "role": "package_photos",
        "relative_path": "asset.png",
        "media_type": "image/png",
        "page_index": 1,
    }
    material.update(overrides)
    return material


class ExtractPageFactsTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch(
            "o2audit_v2.extract.loader.decode_material_page", return_value=_FAKE_IMAGE
        )
        self.mock_decode = patcher.start()
        self.addCleanup(patcher.stop)

    def test_package_page_assembles_valid_facts(self):
        facts = extract_page_facts(_material(), {"face_id": "front"}, Path("."))
        self.assertTrue(is_valid_page_facts(facts))
        self.assertEqual(facts["material_id"], "m-package-1")
        self.assertEqual(facts["page_index"], 1)
        self.assertEqual(facts["inferred_kind"], "package")
        self.assertEqual(facts["width"], 320)
        self.assertEqual(facts["height"], 200)
        self.assertEqual(facts["face_id"], "front")
        self.assertEqual(facts["source_type"], "unknown")

    def test_document_role_maps_to_document(self):
        facts = extract_page_facts(
            _material(material_id="m-doc-1", role="certificate"), {}, Path(".")
        )
        self.assertEqual(facts["inferred_kind"], "document")

    def test_face_id_only_from_context(self):
        without = extract_page_facts(_material(), {}, Path("."))
        self.assertEqual(without["faces"], [])
        with_face = extract_page_facts(_material(), {"face_id": "front"}, Path("."))
        self.assertEqual(with_face["faces"][0]["face_id"], "front")

    def test_source_type_from_context(self):
        facts = extract_page_facts(
            _material(), {"face_id": "front", "source_type": "design"}, Path(".")
        )
        self.assertEqual(facts["source_type"], "design")

    def test_unsafe_relative_path_raises(self):
        with self.assertRaises(ValueError):
            extract_page_facts(_material(relative_path="../outside.png"), {}, Path("."))


class LoaderErrorTest(unittest.TestCase):
    def test_missing_file_raises(self):
        with self.assertRaises((FileNotFoundError, RuntimeError)):
            loader.decode_material_page(Path("does-not-exist.png"), "image/png", 1)

    def test_unsupported_media_type_raises(self):
        with self.assertRaises(RuntimeError):
            loader.decode_material_page(Path("asset.png"), "image/webp", 1)


if __name__ == "__main__":
    unittest.main()
