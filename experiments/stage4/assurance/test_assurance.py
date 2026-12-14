"""Tamper controls for membership, expression erasure, log windows and same-run evidence."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from compact import expand, SOURCES
from controls import plan
from matrix import PIN, decode
from audit import evidence, request
import crosscheck


class Assurance(unittest.TestCase):
    def test_grid_is_pinned_in_both_directions(self):
        rows = plan()
        self.assertEqual(len(rows), 1728)
        self.assertEqual(len({tuple(r["case"]) for r in rows}), len(rows))
        raw = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), PIN)
        for key in rows[0]["expected"]:
            self.assertEqual({r["expected"][key] for r in rows}, {True, False})

    def test_expansion_never_rewrites_substrings_or_ignores_guard_changes(self):
        data = (b"DEFINE\n  cache_guard_4 := (x & y);\n"
                b"  cache_guard_5 := (cache_guard_4 | z);\nASSIGN\n"
                b"  next(q) := cache_guard_5;\n  next(other_cache_guard_4) := a;\n")
        target = b"ASSIGN\n  next(q) := ((x & y) | z);\n  next(other_cache_guard_4) := a;\n"
        self.assertEqual(expand(data), (target, 2))
        self.assertNotEqual(expand(data.replace(b"x & y", b"x | y"))[0], target)
        with self.assertRaises(ValueError):
            expand(data.replace(b"cache_guard_5", b"cache_guard_4"))
        with self.assertRaises(KeyError):
            expand(data.replace(b"cache_guard_4 | z", b"cache_guard_6 | z"))

    def test_projection_keeps_the_original_updates(self):
        data = (b"  cache_source_j3_s6 : 0..4;\n  init(cache_source_j3_s6) := 0;\n"
                b"  next(cache_source_j3_s6) := case\n    enabled : 2;\n"
                b"    TRUE : cache_source_j3_s6;\n  esac;\n")
        original = b"  next(q) := case\n    flag : TRUE;\n    TRUE : q;\n  esac;\n"
        self.assertEqual(SOURCES.sub(b"", data + original), original)
        changed = original.replace(b"flag", b"cache_source_j3_s6 = 1")
        self.assertNotEqual(SOURCES.sub(b"", data + changed), original)

    def test_bad_ctl_window_fails_validation(self):
        log = ("FSM \nNo deadlock state exists\nSEED \n  -> State: 1.1 <-\nPICKED \n"
               "LEFT_t \n-- specification AG !x  is false\n  -> State: 2.1 <-\n"
               "    x = TRUE\nRIGHT_t \nCOMPLETE \n")
        self.assertEqual(decode(log, {"t":"x"}), {"t":True})
        for token in ("No deadlock state exists", "RIGHT_t", "1.1", "AG !x", "x = TRUE"):
            with self.assertRaises(ValueError):
                decode(log.replace(token, "missing"), {"t":"x"})

    def test_bdd_failure_is_not_unreachable(self):
        log = "ENCODED \nBUILT \nLEFT_q_joint \n-- invariant !q_joint  is true\nRIGHT_q_joint \nCOMPLETE \n"
        self.assertIs(crosscheck.decode(log, "q_joint"), False)
        for other in (log + "TYPE ERROR", log.replace("true","false"), log.replace("!q_joint","!y"),
                      log.replace("COMPLETE",""), log.replace("BUILT","")):
            self.assertIsNone(crosscheck.decode(other,"q_joint"))

    def test_wrong_sat_command_or_empty_initial_domain_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            sha=lambda s: hashlib.sha256(s.encode()).hexdigest()
            log=("SEED \n-- invariant FALSE is false\n  -> State: 1.1 <-\nPICKED \n"
                 "LEFT_q \n-- invariant !q is true\nRIGHT_q \nCOMPLETE \n")
            cmd=request(["q"])
            (d/"model.smv").write_text("placeholder")
            for text,body,rc in ((log,cmd,0),(log,cmd,1),(log.replace("1.1","2.1"),cmd,0),
                                 (log,cmd.replace("!q","!x"),0)):
                record=dict(solver=dict(rc=rc,timeout=False),answers={"q":False},log_sha=sha(text),
                            request_sha=sha(body),model=sha("placeholder"))
                (d/"result.json").write_text(json.dumps(record))
                (d/"nusmv.log").write_text(text)
                (d/"request.txt").write_text(body)
                if text==log and body==cmd and rc==0:
                    self.assertEqual(evidence(d,d/"model.smv",["q"])[0],{"q":False})
                else:
                    with self.assertRaises(ValueError):
                        evidence(d,d/"model.smv",["q"])


if __name__ == "__main__":
    unittest.main()
