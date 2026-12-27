"""In-memory mutations only. Require rejection both during scoring and on additional audit."""

import unittest

from audit545 import A, B, load, log_values, strict, time_row
from check540 import check
from measure539 import answers
from score539 import score, table


class Mutation(unittest.TestCase):
    def test_stale(self):
        raw = load(A / "measure.json")
        static = load(A / "static.json")
        row = raw["rows"]["once-either-1111"]
        row["status"] = "unknown"
        self.assertIn("once\tbase\t1\tunknown\t1\tunknown", table(raw, static))
        with self.assertRaises(ValueError):
            strict(row)

    def test_time(self):
        raw = load(A / "measure.json")
        timed = load(A / "timed.json")
        normal = load(A / "normal.json")
        case = next(iter(normal.values()))
        del case["verify_ms"]
        with self.assertRaises(ValueError):
            score(raw, normal, timed)
        with self.assertRaises(ValueError):
            time_row(case, ("compile_ms", "verify_ms"))

    def test_integer(self):
        raw = load(B / "scale.json")
        row = raw["rows"]["1-free-read"][0]
        row["reach"]["all"] = 1
        with self.assertRaises(ValueError):
            check(raw)
        with self.assertRaises(ValueError):
            strict(row)

    def test_solver(self):
        import json

        q = "AG !obs_x"
        doc = {
            "status": "completed-with-unknown-coverage",
            "exit_code": 0,
            "answers_only": True,
            "initial_states_nonempty": True,
            "ctl_initial_states_nonempty": True,
            "properties": [{"expression": q, "value": False}],
        }
        stdout = json.dumps(doc)
        line = "-- specification AG !obs_x  is false\n"
        body = "The transition relation is total: No deadlock state exists\n-- specification FALSE  is false\n-- invariant FALSE  is false\n"
        suffix = "--- verification summary ---\n" + stdout
        self.assertEqual(log_values(body + line + suffix, stdout), {q: False})
        for fake in (
            "",
            line * 2,
            line.replace("is false", "is true"),
            line + "ERROR: bad syntax\n",
        ):
            log = body + fake + suffix
            with self.assertRaises(ValueError):
                answers(doc, log.encode(), {"p_x": q})
            with self.assertRaises(ValueError):
                log_values(log, stdout)


if __name__ == "__main__":
    unittest.main()
