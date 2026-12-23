"""Fictitious responses only. Never infer human labels from these tests."""

import csv
import io
import unittest
from copy import deepcopy

from review import HEAD, compare, load, parse, render


def sample():
    return [[k, "足りる", "可", "不可", "不可", "説明", ""] for k in load()[1]]


def text(rows):
    f = io.StringIO()
    c = csv.writer(f)
    c.writerow(HEAD)
    c.writerows(rows)
    return f.getvalue()


class TestReview(unittest.TestCase):
    def test_blank(self):
        files = render()
        self.assertEqual(len(parse(files["回答票.csv"].decode("utf-8-sig"), True)), 20)
        self.assertEqual(files["問題.md"].count(b"~~~yaml"), 40)
        for term in [b"expected", b"reason", b"v186-", b"undefined"]:
            self.assertNotIn(term, files["問題.md"])

    def test_partial(self):
        a = sample()
        a[0][1:] = ["不足", "可", "保留", "保留", "説明", "不足項目"]
        b = deepcopy(a)
        b[1][3] = "可"
        d = compare(parse(text(a)), parse(text(b[::-1])))
        self.assertEqual(d["復元"], {"ともに保留": 1, "同じ判断": 18, "不一致": 1})

    def test_reject(self):
        for i, value in [
            (0, sample()[1][0]),
            (1, "不足"),
            (2, "-"),
            (3, "保留"),
            (4, "可"),
            (5, ""),
        ]:
            a = sample()
            a[0][i] = value
            with self.assertRaises(ValueError):
                parse(text(a))
        with self.assertRaises(ValueError):
            parse(text(sample()[1:]))


if __name__ == "__main__":
    unittest.main()
