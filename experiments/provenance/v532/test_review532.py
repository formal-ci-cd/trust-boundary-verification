"""Use synthetic arrays only. Never fill, save or publish a real assessment."""

import unittest

from review532 import compare, template


def synthetic():
    return [["column"] * 18] + [
        ["TEST", version, "Artifact", "2", "対応", "含む", "両側あり", "-", "-"]
        + [""] * 9
        for version in ("前", "後")
    ]


def fixture(token):
    rows = synthetic()
    for row in rows[1:]:
        row[9:] = [
            token,
            "なし",
            "test-only|固定条件",
            "外部fork|合成イベント",
            "書込不可|合成送信元",
            "書込可|合成受信先",
            "復元|合成経路",
            "到達",
            "TEST/" + row[1] + "|synthetic:L1",
        ]
    return rows


class Sheet(unittest.TestCase):
    def setUp(self):
        self.a, self.b = fixture("test-a"), fixture("test-b")

    def counts(self):
        return compare(synthetic(), self.a, self.b)["候補の前後組"]

    def test_real_template_stays_blank(self):
        base = template()
        self.assertTrue(all(not any(row[9:]) for row in base[1:]))
        result = compare(base, base, base)
        self.assertEqual(result["採用可能"], 0)
        self.assertEqual(result["構文候補外"], 8)
        self.assertEqual(result["候補の前後組"], {"一致": 0, "保留": 1, "相違": 0})

    def test_two_versions_one_pair(self):
        for vote in (self.a, self.b):
            vote[2][14] = "書込不可|合成権限縮小"
            vote[2][16] = "不達"
        self.assertEqual(self.counts()["一致"], 1)
        self.b[2][14] = "書込可|合成受信先"
        self.b[2][16] = "到達"
        self.assertEqual(self.counts()["相違"], 1)

    def test_same_verdict_different_claims(self):
        self.a[1][14] = "書込不可|合成権限縮小"
        self.b[1][15] = "遮断|合成遮断"
        for vote in (self.a, self.b):
            vote[1][16] = "不達"
        self.assertEqual(self.counts()["相違"], 1)

    def test_do_not_adopt_incomplete_or_nonblind(self):
        for idx, value in (
            (10, "あり"),
            (11, "other|合成別条件"),
            (16, "対象外"),
            (16, "未確定"),
        ):
            with self.subTest(idx=idx, value=value):
                self.b = fixture("test-b")
                self.b[2][idx] = value
                self.assertEqual(self.counts()["保留"], 1)
        self.b = synthetic()
        self.assertEqual(self.counts()["保留"], 1)
        self.b[1] = fixture("test-b")[1]
        self.assertEqual(self.counts()["保留"], 1)

    def test_reject_tampering_and_missing_evidence(self):
        for idx, value in [(i, "") for i in range(9, 18)] + [
            (0, "OTHER"),
            (1, "後"),
            (5, "含まず"),
            (10, "不明"),
            (13, "書込可|合成送信元"),
            (14, "書込可|"),
            (15, "遮断|合成遮断"),
            (16, "不達"),
            (17, "TEST/後|synthetic:L1"),
            (17, "TEST/前|synthetic"),
        ]:
            with self.subTest(idx=idx, value=value):
                self.b = fixture("test-b")
                self.b[1][idx] = value
                with self.assertRaises(ValueError):
                    self.counts()

    def test_identity_and_roster(self):
        for b in [
            fixture("ＴＥＳＴ-Ａ"),
            self.b[:-1],
            self.b + [self.b[2]],
            [self.b[0], self.b[1], self.b[1]],
        ]:
            with self.assertRaises(ValueError):
                compare(synthetic(), self.a, b)
        self.b[2][9] = "test-c"
        with self.assertRaises(ValueError):
            self.counts()


if __name__ == "__main__":
    unittest.main()
