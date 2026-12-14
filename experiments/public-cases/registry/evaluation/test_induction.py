"""Host-side controls for both the invariant parser and the sufficient-condition rule."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import induction
import strengthen

EXPLICIT, POSSIBLE = induction.KEYS


def solve(request, enable):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "model.smv").write_text(f"""MODULE main
VAR
  {POSSIBLE} : boolean;
  {EXPLICIT} : boolean;
  always_off : boolean;
  becomes_on : boolean;
ASSIGN
  init({POSSIBLE}) := FALSE;
  next({POSSIBLE}) := {enable};
  init({EXPLICIT}) := FALSE;
  next({EXPLICIT}) := {EXPLICIT};
  init(always_off) := FALSE;
  next(always_off) := always_off;
  init(becomes_on) := FALSE;
  next(becomes_on) := TRUE;
""")
        return subprocess.run([induction.SMV, "-int"], input=request, text=True, cwd=d,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=10, check=True).stdout


class EvidenceTests(unittest.TestCase):
    def test_explicit_answer_and_counterexample_required(self):
        log = solve(induction.request(3), "TRUE")
        self.assertEqual(induction.decode(log, 3), {EXPLICIT: False, POSSIBLE: True})
        for token in ("COMPLETE", "-> State: 1.1 <-", f"{POSSIBLE} = TRUE", f"!{EXPLICIT} "):
            with self.subTest(token=token):
                self.assertIsNone(induction.decode(log.replace(token, "omitted"), 3))

    def test_no_verdict_at_bound(self):
        body = solve(induction.request(0), "TRUE")
        self.assertEqual(induction.decode(body, 0), {EXPLICIT: None, POSSIBLE: None})
        self.assertIsNone(induction.decode(body, 32))

    def test_extra_predicate_can_fail_even_when_target_is_unreachable(self):
        extra = [["always_off"], ["becomes_on"]]
        log = solve(strengthen.request(extra), "FALSE")
        a, b = strengthen.decode(log, extra)
        self.assertEqual(list(a.values()), ["proved", "proved"])
        self.assertEqual(list(b.values()), ["refuted-strengthening"] * 2)
        self.assertFalse(induction.decode(solve(induction.request(), "FALSE"))[POSSIBLE])
        for invalid in (log + "\nTYPE ERROR\n", log.replace("always_off", "becomes_on"),
                        log.replace("RIGHT_dual_1", ""), log.replace(POSSIBLE, EXPLICIT)):
            with self.assertRaises(ValueError):
                strengthen.decode(invalid, extra)

    def test_cannot_hide_positive_target(self):
        extra = [["always_off"], ["becomes_on"]]
        log = solve(strengthen.request(extra), "TRUE")
        self.assertTrue(all(set(r.values()) == {"refuted-strengthening"} for r in strengthen.decode(log, extra)))
        with self.assertRaises(ValueError):
            strengthen.formula(["x) & FALSE"])


if __name__ == "__main__":
    unittest.main()
