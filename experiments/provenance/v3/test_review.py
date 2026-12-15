"""Exercise vote matching on fictional documents only, never on study labels."""

from pathlib import Path
import tempfile
import unittest
import csv
import json
from unittest.mock import patch

import adjudication as a
import review_record as r


class Ballots(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        d = Path(temp.name)
        for m in (a, r):
            p = patch.object(m, "HERE", d)
            p.start()
            self.addCleanup(p.stop)
        (d / "annotation.csv").write_text(
            "case,version\n" + "".join(f"demo-{i},dummy\n" for i in range(20))
        )
        (d / "protocol.md").write_text("Fictional test only")
        source = []
        for i in range(71):
            f = d / f"file-{i}.txt"
            f.write_text(f"test {i}")
            source.append(
                dict(case=f"demo-{i % 20}", version="dummy", path=f.name, sha256=a.digest(f))
            )
        (d / "index.json").write_text(json.dumps(source))
        self.root = d / "packet"
        a.prepare(d, self.root)
        self.ids = sorted(r.materials(self.root))

    def sheet(self, role, **changes):
        path = (
            self.root / role / "review.csv" if role in ("A", "B") else self.root / "discussion.csv"
        )
        with path.open("w", newline="") as f:
            out = csv.DictWriter(f, a.COLUMNS)
            out.writeheader()
            for i, ident in enumerate(self.ids):
                row = dict.fromkeys(a.COLUMNS, "yes")
                row.update(
                    input=ident,
                    path_id="path",
                    reviewer=role,
                    assumptions="same",
                    evidence="dummy line 2",
                    notes="",
                )
                if i == 0:
                    row.update(changes)
                out.writerow(row)
        return path

    def test_ungraded_or_modified(self):
        self.sheet("A")
        with self.assertRaisesRegex(ValueError, "ungraded"):
            r.record(self.root)
        self.sheet("B")
        self.assertEqual(a.compare(self.root), {"agree": 20})
        next((self.root / "B").glob("item-*/*.txt")).write_text("altered")
        with self.assertRaisesRegex(ValueError, "changed source"):
            r.record(self.root)

    def test_overlap(self):
        self.sheet("A")
        for change, want in [
            ({"policy": "changed"}, {"unmatched": 1}),
            ({"assumptions": "different"}, {"unmatched": 1}),
            ({"path_id": "other"}, {"unmatched": 2}),
            ({"joint": "unknown"}, {"undetermined": 1}),
            ({"joint": "no", "read": "no"}, {"disagree": 1}),
        ]:
            self.sheet("B", **change)
            self.assertEqual(a.compare(self.root), {"agree": 19, **want})

    def test_lock(self):
        self.sheet("A")
        self.sheet("B", joint="unknown")
        prior = self.root / "votes.json"
        r.write_new(prior, r.record(self.root))
        with self.assertRaises(FileExistsError):
            r.write_new(prior, {})
        with self.assertRaisesRegex(ValueError, "missing explanation"):
            r.freeze(self.root, prior, self.sheet("consensus"))
        decision = self.sheet("consensus", joint="unknown", notes="incomplete evidence")
        self.assertEqual(
            r.freeze(self.root, prior, decision)["joint_by_path"], dict(yes=19, unknown=1)
        )
        self.sheet("B", joint="no")
        with self.assertRaisesRegex(ValueError, "votes or materials"):
            r.freeze(self.root, prior, decision)


if __name__ == "__main__":
    unittest.main()
