"""[Owner: Role B] 视觉几何检测的回归测试。

重点覆盖 `_assign_carrier` 里 HoughLinesP 返回数组的解包：不同 OpenCV 版本下
``HoughLinesP`` 可能返回 ``(N, 1, 4)`` 或 ``(N, 4)``，这里必须用
``reshape(-1, 4)`` 统一成 ``[x1, y1, x2, y2]`` 再解包，否则会迭代到
``numpy.int32`` 标量抛出 ``TypeError``。
"""
from __future__ import annotations

import unittest

import numpy as np

from o2audit_v2.extract import geometry


class _FakeCv2:
    """只提供 `_assign_carrier` 用到的最小 cv2 接口。"""

    COLOR_RGB2GRAY = 6
    ADAPTIVE_THRESH_GAUSSIAN_C = 1
    THRESH_BINARY_INV = 1
    RETR_EXTERNAL = 0
    CHAIN_APPROX_SIMPLE = 2

    def __init__(self, lines):
        self._lines = lines

    def cvtColor(self, image, code):
        return np.zeros(image.shape[:2], dtype=np.uint8)

    def GaussianBlur(self, src, ksize, sigma):
        return src

    def adaptiveThreshold(self, src, maxval, method, thresh_type, block, c):
        return src

    def findContours(self, image, mode, method):
        contour = np.array([[0, 0], [100, 0], [100, 80], [0, 80]], dtype=np.int32)
        return [contour], None

    def contourArea(self, contour):
        return 8000.0

    def boundingRect(self, contour):
        return (10, 10, 100, 80)

    def Canny(self, image, threshold1, threshold2):
        return image

    def HoughLinesP(self, image, rho, theta, threshold, minLineLength=None, maxLineGap=None):
        return self._lines


class CarrierAssignmentTest(unittest.TestCase):
    def _panel(self) -> dict:
        return {
            "bbox": [0.02, 0.02, 0.98, 0.98],
            "carrier": {"type": "unknown", "connection_visible": None},
        }

    def _assert_tag(self, lines: np.ndarray) -> None:
        image = np.zeros((200, 300, 3), dtype=np.uint8)
        panel = self._panel()
        geometry._assign_carrier(_FakeCv2(lines), image, panel)
        self.assertEqual(panel["carrier"]["type"], "tag")
        self.assertIs(panel["carrier"]["connection_visible"], True)

    def test_hough_lines_shape_1x4(self):
        """HoughLinesP 返回 (N, 1, 4) 时正确解包。"""
        self._assert_tag(np.array([[[5, 5, 200, 150]]], dtype=np.int32))

    def test_hough_lines_shape_2d(self):
        """HoughLinesP 返回 (N, 4) 时正确解包（旧 ``lines[:, 0]`` 会迭代标量崩溃）。"""
        self._assert_tag(np.array([[5, 5, 200, 150]], dtype=np.int32))


if __name__ == "__main__":
    unittest.main()
