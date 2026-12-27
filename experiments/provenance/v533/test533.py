"""Test log admission and the receiver comparison without launching external commands."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v443"))
import compare443
import fixed533
import test443
from check533 import compare, fixed_counts, validated
from offline533 import HERE, OUT, evidence, read, sources


class ReceiverComparison(unittest.TestCase):
    def test_archived_conditions(self):
        doc = read((HERE / "records.json").read_bytes())
        result = compare(doc)
        obs = doc["records"]
        self.assertEqual(obs["base"]["alerts"], obs["read"]["alerts"])
        after = obs["skip"]["alerts"]["zizmor"].copy()
        before = obs["base"]["alerts"]["zizmor"].copy()
        before.remove(["zizmor/unpinned-uses", [["reader.yml", 23, 23]]])
        self.assertEqual(before, after)
        for mode in ("base", "read", "skip"):
            for cond, model in result["cases"][mode]["reachable"].items():
                self.assertEqual(model["pr_artifact_boundary"], mode == "base")
                self.assertEqual(model["failure_receipt"], mode != "skip")
                self.assertTrue(model["success_receipt"])
                self.assertEqual(model["a_gain"], mode == "base" and cond == "free")
                self.assertEqual(model["a_plain"], mode == "read" and cond == "free")

    def test_reusable_presence(self):
        self.assertEqual(len(fixed_counts()), 11)
        doc = read((HERE / "fixed-records.json").read_bytes())
        del doc["inputs"]["call"]["hashes"]["library.yml"]
        with self.assertRaises(ValueError):
            validated(doc, fixed533.inputs(), "fixed-inputs.json")

    def test_mock_diagnostics(self):
        with tempfile.TemporaryDirectory(
            prefix="v533-tests-", dir=OUT if OUT.exists() else None
        ) as tmp:
            d = Path(tmp) / "case"
            with patch.object(compare443, "sources", sources):
                sid = test443.fixture(d)
            self.assertEqual(len(compare(evidence(d))["cases"]), 3)
            folder = d / "codeql" / sid
            source = d / "inputs" / sid / ".github/workflows/source.yml"
            for path in (
                source,
                d / "zizmor" / (sid + ".log"),
                folder / "db.log",
                folder / "default.sarif",
                folder / "broad.log",
            ):
                raw = path.read_bytes()
                path.write_bytes(b"")
                with self.assertRaises(ValueError):
                    evidence(d)
                path.write_bytes(raw)
            sarif = folder / "default.sarif"
            doc = read(sarif.read_bytes())
            doc["runs"][0]["invocations"][0]["executionSuccessful"] = False
            sarif.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                evidence(d)


if __name__ == "__main__":
    with patch("subprocess.Popen", side_effect=AssertionError("no external commands")):
        unittest.main()
