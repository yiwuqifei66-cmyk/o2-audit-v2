"""[Owner: Role B] OCR 封装回归测试：兼容两代 rapidocr 返回形态。

旧 ``rapidocr_onnxruntime`` 返回 ``(list, elapse)`` 元组，新 ``rapidocr>=3``
返回 ``RapidOCROutput``（``boxes/txts/scores``）。二者都要能被
``extract_ocr_lines`` 正确归一化，引擎不可用/空结果时优雅返回空列表。
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from o2audit_v2.extract import ocr


class ExtractOcrLinesTest(unittest.TestCase):
    def _extract_with(self, engine_output) -> list:
        class FakeEngine:
            def __call__(self, image):
                return engine_output

        image = np.zeros((100, 300, 3), dtype=np.uint8)
        with mock.patch.object(ocr, "_get_engine", return_value=FakeEngine()):
            return ocr.extract_ocr_lines(image)

    def test_new_object_api(self):
        box_a = [[0, 0], [200, 0], [200, 40], [0, 40]]      # 顶上一行
        box_b = [[0, 60], [300, 60], [300, 100], [0, 100]]   # 下面一行
        out = SimpleNamespace(boxes=[box_b, box_a], txts=["批次号：A1", "型号：EDU-753"], scores=[0.99, 0.97])
        lines = self._extract_with(out)
        self.assertEqual([line["text"] for line in lines], ["型号：EDU-753", "批次号：A1"])
        self.assertEqual(lines[0]["bbox"], [0.0, 0.0, 0.666667, 0.4])

    def test_old_tuple_api(self):
        box = [[0, 0], [200, 0], [200, 40], [0, 40]]
        lines = self._extract_with(([[box, "型号：EDU-753", 0.98]], 0.123))
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["text"], "型号：EDU-753")

    def test_new_object_empty(self):
        out = SimpleNamespace(boxes=None, txts=None, scores=None)
        self.assertEqual(self._extract_with(out), [])


if __name__ == "__main__":
    unittest.main()
