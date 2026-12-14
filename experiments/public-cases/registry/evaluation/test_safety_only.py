"""Exercise the direct CTL parser on a tiny terminating observation with a self-loop."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from safety_only import KEYS, SMV, decode, request


class DirectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "model.smv").write_text(
                f"MODULE main\nVAR x : boolean;\nDEFINE\n  {KEYS[0]} := x;\n"
                f"  {KEYS[1]} := !x;\nASSIGN\n  init(x) := FALSE;\n  next(x) := x;\n")
            cls.log = subprocess.run([SMV, "-dynamic", "-int"], cwd=d, text=True, input=request(),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     timeout=10, check=True).stdout

    def test_polarity_and_scope(self):
        self.assertEqual(decode(self.log), {KEYS[0]: False, KEYS[1]: True})
        self.assertNotIn("check_fsm", request())
        self.assertNotIn("print_reachable_states", request())

    def test_no_partial_or_vacuous_answers(self):
        for bad in ["COMPLETE", "-> State: 1.1 <-", "PICKED", "LEFT_" + KEYS[1], "AG !" + KEYS[0]]:
            with self.subTest(bad=bad):
                self.assertIsNone(decode(self.log.replace(bad, "omitted")))

    def test_wrong_or_duplicate_answer(self):
        self.assertIsNone(decode(self.log.replace("AG !" + KEYS[0], "AG !" + KEYS[1])))
        self.assertIsNone(decode(self.log + "\n-- specification AG !x is true\n"))
        self.assertIsNone(decode(self.log + "\nTYPE ERROR\n"))


if __name__ == "__main__":
    unittest.main()
