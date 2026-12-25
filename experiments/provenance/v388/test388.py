"""In-memory negative controls. No new compiler or solver calls."""

import gzip
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import check388
from replay388 import BINARY, FLAG, WORKERS, metadata, read, sha, template, variants


class Fixture:
    def __init__(self, labels, rows):
        raw = b"".join(template.encode(row) for row in rows)
        packed = gzip.compress(raw)
        self.data = packed
        self.info = {
            "phase": "pilot",
            "bin": BINARY,
            "workers": WORKERS,
            "pairs": 2,
            "compilations": 4,
            "labels": sha(template.encode(labels)),
            "file_sha": sha(packed),
            "compressed_bytes": len(packed),
            "rows_sha": sha(raw),
            "seconds": 1,
        }

    def __truediv__(self, name):
        return SimpleNamespace(
            read_bytes=lambda: {
                "run.json": template.encode(self.info),
                "hashes.jsonl.gz": self.data,
            }[name]
        )


class Verification(unittest.TestCase):
    def setUp(self):
        self.labels, panel = metadata()
        self.keys = sorted(panel)[:2]
        self.tables = {
            scope: {
                k: [
                    "0" * 48,
                    *[sha(f"{scope}/{k}/{name}".encode()) for name in check388.FIELDS],
                ]
                for k in self.keys
            }
            for scope in check388.SCOPES
        }
        self.rows = [check388.old_line(self.tables, k) for k in self.keys]

    def trial(self, fx):
        with patch.object(check388, "keys", return_value=(self.labels, self.keys)):
            return check388.measured(fx, self.tables, "pilot")

    def test_accept(self):
        fx = Fixture(self.labels, self.rows)
        self.assertEqual(self.trial(fx), fx.info)

    def test_missing_reordered_extra_duplicate(self):
        x, y = self.rows
        for sample in ([x], [y, x], [x, y, y], [x, x]):
            with self.assertRaises(ValueError):
                self.trial(Fixture(self.labels, sample))

    def test_scope_swap_and_every_digest(self):
        # Recompute even the outer SHA. The row must still match its archived side.
        for pos in (1, 2):
            for index in range(3):
                rows = deepcopy(self.rows)
                rows[0][pos][index] = "e" * 64
                with self.assertRaises(ValueError):
                    self.trial(Fixture(self.labels, rows))
        rows = deepcopy(self.rows)
        rows[0][1:] = rows[0][1:][::-1]
        with self.assertRaises(ValueError):
            self.trial(Fixture(self.labels, rows))

    def test_binding(self):
        for name in ("labels", "bin", "rows_sha", "file_sha"):
            fx = Fixture(self.labels, self.rows)
            fx.info[name] = "0" * 64
            with self.assertRaises(ValueError):
                self.trial(fx)

    def test_scope_only(self):
        _, panel = metadata()
        for k in panel:
            direct, ancestor = variants(k)
            a = read(direct.pop("settings.json"))
            b = read(ancestor.pop("settings.json"))
            self.assertEqual(direct, ancestor)
            self.assertIs(b.pop(FLAG), True)
            self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
