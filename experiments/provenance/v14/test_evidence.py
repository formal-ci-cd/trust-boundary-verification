"""Small negative tests for the final evidence join. Standard library only."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from alternative import verdict
from check_summary import partition
from replay_audit import confirm, xml_read
from resolve import put


class JoinTests(unittest.TestCase):
    def test_wrong_model(self):
        with self.assertRaises(ValueError):
            put({"model": "x", "evidence": {}}, "walk", "present", "y")

    def test_no_majority_vote(self):
        row = {"model": "x", "evidence": {}}
        for method, result in [
            ("primary", "unknown"),
            ("trace1", "present"),
            ("trace2", "present"),
        ]:
            put(row, method, result, "x")
        self.assertEqual(row["result"], "present")
        with self.assertRaises(ValueError):
            put(row, "proof", "absent", "x")

    def test_no_duplicate_method(self):
        row = {"model": "x", "evidence": {}}
        put(row, "direct", "absent", "x")
        with self.assertRaises(ValueError):
            put(row, "direct", "absent", "x")

    def test_restricted_miss_is_not_a_verdict(self):
        for invalid in ("unconfirmed", "timeout", "unexpressed"):
            with self.assertRaises(ValueError):
                put({"model": "x", "evidence": {}}, "direct", invalid, "x")

    def test_accepted_cells_must_reconcile(self):
        row = {
            "direct": {"unknown": 1},
            "overall": {"absent": 1},
            "changes": {"unknown -> absent": 1},
            "n": 1,
            "direct_exits": {"0": 1},
            "direct_consistency": {"proved": 1},
        }
        partition(row)
        for replacement in (
            {"changes": {"unknown -> absent": 2}},
            {"changes": {"present -> absent": 1}},
            {"n": 2},
            {"direct": {"pending": 1}},
        ):
            with self.assertRaises(ValueError):
                partition({**row, **replacement})


class EvidenceTests(unittest.TestCase):
    def test_verdict_requires_initial_set_and_termination(self):
        data = b"START\n-- invariant FALSE  is false\n  -> State: 1.1 <-\nCORE\n-- invariant !v3_received  is true\nEND\n"
        self.assertEqual(verdict(data, 0), "absent")
        for old, new in [
            (b"END", b""),
            (b"is false", b"is true"),
            (b"1.1", b"1.2"),
            (b"v3_received", b"v3_created"),
            (b"CORE", b"CORE\nCORE"),
        ]:
            self.assertEqual(verdict(data.replace(old, new), 0), "unknown")
        for code in (1, 124, 137):
            self.assertEqual(verdict(data, code), "unknown")
        for message in (b"TYPE ERROR", b"Out of memory", b"lack of memory"):
            self.assertEqual(verdict(data + message, 0), "unknown")

    def test_complete_replay_requires_every_step(self):
        raw = b"BEGIN\nTrace is stored at 1 index\n-- executing step 1 ... ok\nTrace 1 execution completed successfully.\n1 steps performed.\nCOMPLETE\n"
        confirm(raw, 0, 1)
        for old, new in [
            (b"step 1", b"step 2"),
            (b"1 steps", b"2 steps"),
            (b"COMPLETE", b""),
            (b"ok", b"failed"),
        ]:
            with self.assertRaises(ValueError):
                confirm(raw.replace(old, new), 0, 1)
        with self.assertRaises(ValueError):
            confirm(raw, 124, 1)

    def test_first_occurrence_and_alignment(self):
        doc = """<counter-example>
        <node><state id="1"><value variable="object_0">FALSE</value></state>
        <input id="2"><value variable="actor">1</value></input></node>
        <node><state id="2"><value variable="object_0">TRUE</value></state></node>
        <loops/></counter-example>"""
        with TemporaryDirectory() as d:
            f = Path(d) / "prefix.xml"
            f.write_text(doc)
            self.assertEqual(xml_read(f, "save"), 1)
            for old, new in (
                ("FALSE", "TRUE"),
                ("TRUE", "FALSE"),
                ('input id="2"', 'input id="1"'),
                ("<loops/>", "<loops>1</loops>"),
            ):
                f.write_text(doc.replace(old, new))
                with self.assertRaises(ValueError):
                    xml_read(f, "save")


if __name__ == "__main__":
    unittest.main()
