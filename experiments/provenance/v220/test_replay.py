"""A replay must use the actual second query even if only its timing changed."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from recount import V, compare_prior, read, score


class TestReplay(unittest.TestCase):
    def test_new_rows(self):
        old = read(V / "v219/results.json")
        raw = read(V / "v220/results.json")
        changed = copy.deepcopy(old)
        changed["31-same"]["coi"]["ms"] = 123456.0
        with tempfile.TemporaryDirectory() as root:
            wd = Path(root)
            (wd / "results.json").write_text(json.dumps(changed))
            dst = io.StringIO()
            with redirect_stdout(dst):
                score(raw, None, wd)
            self.assertIn("123.46", dst.getvalue())
        self.assertEqual(compare_prior(raw, raw, old, changed), [])
        changed["31-same"]["coi"].update(answers=None, status="timeout")
        self.assertEqual(
            compare_prior(raw, raw, old, changed), [("31-same-2", "ok", "timeout")]
        )
        changed["31-same"]["single"] = "changed"
        with self.assertRaises(ValueError):
            compare_prior(raw, raw, old, changed)


if __name__ == "__main__":
    unittest.main()
