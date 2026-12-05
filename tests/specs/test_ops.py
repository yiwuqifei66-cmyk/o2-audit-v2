"""[Owner: Role A] 共享算子单测：归一化 / 公历日期 / Decimal 单位 / 集合 / 文本。"""

from __future__ import annotations

import unittest

from o2audit_v2.engine import ops


class NormalizeTest(unittest.TestCase):
    def test_model_ignores_case_space_hyphen(self):
        self.assertEqual(ops.normalize_model_key(" EDU - 753 "), "edu753")
        self.assertEqual(ops.normalize_model_key("edu753"), "edu753")
        self.assertEqual(ops.normalize_model_key("ＥＤＵ－７５３"), "edu753")

    def test_model_keeps_o_and_zero_distinct(self):
        self.assertNotEqual(ops.normalize_model_key("EDU-O53"), ops.normalize_model_key("EDU-053"))
        self.assertNotEqual(ops.normalize_model_key("EDU-I53"), ops.normalize_model_key("EDU-153"))

    def test_number_only_nfkc_and_strip(self):
        self.assertEqual(ops.normalize_number(" ＱＬＡＢ－７５３８２６ "), "QLAB-753826")
        # 内部空格不得被吞掉，否则 "QLAB- 753826" 会被误判成合法编号
        self.assertNotEqual(ops.normalize_number("QLAB- 753826"), "QLAB-753826")


class DateTest(unittest.TestCase):
    def test_real_gregorian(self):
        self.assertTrue(ops.is_valid_date("2032-02-29"))
        self.assertFalse(ops.is_valid_date("2031-02-29"))
        self.assertFalse(ops.is_valid_date("2029-02-30"))
        self.assertFalse(ops.is_valid_date("2029-2-3"))
        self.assertFalse(ops.is_valid_date(None))

    def test_closed_window(self):
        self.assertTrue(ops.date_window_ok("2029-07-12", "2029-01-01", "2029-07-12"))
        self.assertTrue(ops.date_window_ok("2029-01-01", "2029-01-01", "2029-07-12"))
        self.assertFalse(ops.date_window_ok("2029-07-13", "2029-01-01", "2029-07-12"))
        self.assertFalse(ops.date_window_ok("2029-07-12", "2029-07-12", "2029-01-01"))
        self.assertIsNone(ops.date_window_ok("2029-07-12", None, "2029-07-12"))

    def test_add_days(self):
        self.assertEqual(ops.add_days("2029-01-30", 30), "2029-03-01")
        self.assertEqual(ops.add_days("2028-02-28", 1), "2028-02-29")


class UnitTest(unittest.TestCase):
    def test_convert_only_declared_pairs(self):
        self.assertEqual(ops.convert(1, "L", "mL"), 1000)
        self.assertEqual(ops.convert(1, "kg", "g"), 1000)
        self.assertEqual(ops.convert(1, "cm", "mm"), 10)
        self.assertIsNone(ops.convert(1, "L", "g"))

    def test_relative_diff_exact_one_percent(self):
        self.assertTrue(ops.relative_diff_le(750, 757.5, "0.01"))
        self.assertFalse(ops.relative_diff_le(750, 757.6, "0.01"))
        self.assertIsNone(ops.relative_diff_le(0, 10, "0.01"))


class FormatTest(unittest.TestCase):
    def test_matches_format(self):
        self.assertTrue(ops.matches_format("QLAB-753826", "QLAB-[0-9]{6}"))
        self.assertFalse(ops.matches_format("QLAB-75382", "QLAB-[0-9]{6}"))
        self.assertFalse(ops.matches_format("QLAB-7538266", "QLAB-[0-9]{6}"))
        self.assertFalse(ops.matches_format("QLAB-75382A", "QLAB-[0-9]{6}"))

    def test_split_multi(self):
        self.assertEqual(ops.split_multi("EDU-753，EDU-268、EDU-9;X"), ["EDU-753", "EDU-268", "EDU-9", "X"])
        self.assertEqual(ops.split_multi(None), [])

    def test_set_and_text(self):
        self.assertTrue(ops.set_equals(["a", "b"], ["b", "a"]))
        self.assertFalse(ops.set_equals(["a"], ["a", "b"]))
        self.assertTrue(ops.text_contains_all("仅供练习使用", ["仅供", "练习使用"]))
        self.assertIsNone(ops.text_exact(None, "Keep dry"))


if __name__ == "__main__":
    unittest.main()
