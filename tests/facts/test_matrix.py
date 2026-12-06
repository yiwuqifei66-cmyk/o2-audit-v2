"""[Owner: Role B] 二维矩阵检测回归测试：HoughLinesP 输出的 reshape 解包。

不同 OpenCV 版本下 ``HoughLinesP`` 可能返回 ``(N, 1, 4)`` 或 ``(N, 4)``；
这里必须统一成 ``[x1, y1, x2, y2]`` 再解包，否则会迭代到 ``numpy.int32``
标量抛 ``TypeError``。
"""
from __future__ import annotations

import unittest

import numpy as np

from o2audit_v2.extract import matrix


class _FakeCv2:
    def __init__(self, lines):
        self._lines = lines

    def Canny(self, image, threshold1, threshold2):
        return image

    def HoughLinesP(self, image, rho, theta, threshold, minLineLength=None, maxLineGap=None):
        return self._lines


class GridLinesTest(unittest.TestCase):
    def _assert_grid(self, lines: np.ndarray) -> None:
        gray = np.zeros((100, 200), dtype=np.uint8)
        horizontal, vertical = matrix._detect_grid_lines(_FakeCv2(lines), gray)
        self.assertEqual(horizontal, [50])
        self.assertEqual(vertical, [80])

    def test_hough_lines_shape_1x4(self):
        """HoughLinesP 返回 (N, 1, 4) 时正确解包。"""
        self._assert_grid(np.array([[[0, 50, 100, 50]], [[80, 0, 80, 100]]], dtype=np.int32))

    def test_hough_lines_shape_2d(self):
        """HoughLinesP 返回 (N, 4) 时正确解包（旧 ``lines[:, 0]`` 会迭代标量崩溃）。"""
        self._assert_grid(np.array([[0, 50, 100, 50], [80, 0, 80, 100]], dtype=np.int32))


if __name__ == "__main__":
    unittest.main()
