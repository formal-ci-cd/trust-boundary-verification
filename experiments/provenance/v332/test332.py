"""Local consistency checks. Completed/failed reruns below are memory-only test doubles."""

import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import progress332 as p
from summarize332 import check, interim, pair, render


def finalized():
    """Keep existing answers, mark all unfinished synthetic records as unknown."""
    out = interim()
    for k, r in out["rows"].items():
        for m in p.ALL_MODES:
            if not r[m].get("pending"):
                continue
            x = deepcopy(out["rows"]["10-chain-K"][m])
            for name in ("answers", "errors", "reachable", "model"):
                x.pop(name, None)
            if m == "full":
                x["probe"] = p.sha(k.encode())
            x.update(
                unknown="timeout",
                timeout=m != "single",
                exit=-9 if m != "single" else 1,
            )
            if m == "single":
                x["query"] = None
            r[m] = x
    out["counts"] = p.recount(out, emit=False)
    return out


def collected(direct, bad=False):
    """Exercise both collectors without disk, network, or solver calls."""
    out = finalized()
    src, extra, sw, b, output = map(
        Path, ("primary", "supplement", "sweep", "binary", "out")
    )
    raw = {}
    for k, row in out["rows"].items():
        raw[k] = {f: row[f] for f in p.FIELDS}
        for mode in p.MODES:
            raw[k][mode] = {"cmd": ["test"], **row[mode]}
    declared = deepcopy(raw)
    if bad:
        declared["10-chain-R"]["grouped"]["elapsed_ms"] += 1
    digests = {b"binary": out["tools"][0], b"solver": out["tools"][1]}
    original_sha = p.sha
    original_read = Path.read_bytes

    def read_bytes(path):
        if path == src / "results.json":
            return p.frozen(
                {
                    "pin": out["pin"],
                    "cap": out["cap"],
                    "tools": out["tools"],
                    "rows": declared,
                }
            )
        if path.name in ("binary", "solver"):
            return path.name.encode()
        return original_read(path)

    def exists(path):
        key = (path.parent.name, path.stem)
        if direct:
            return True
        return (key in p.EXTRA) == (path.parent.parent == extra) or (
            bad and key in p.EXTRA
        )

    def prepare(path, *args):
        return {k: raw[path.name][k] for k in p.FIELDS}

    def solve(path, rec, mode, *args):
        supplement = not direct and (path.name, mode) in p.EXTRA
        p.require(path.parent == (extra if supplement else src), "wrong origin")
        return raw[path.name][mode]

    def many(src, sweep, k, b, row, reduced):
        return out["rows"][k]["compact" if reduced else "full"]

    with (
        patch.object(p.shutil, "which", return_value="solver"),
        patch.object(p, "sha", lambda x: digests.get(x, original_sha(x))),
        patch.object(Path, "read_bytes", read_bytes),
        patch.object(Path, "is_file", exists),
        patch.object(Path, "exists", exists),
        patch.object(p, "prepare", prepare),
        patch.object(p, "solve", solve),
        patch.object(p, "answer_many", many),
        patch.object(p, "dump") as save,
        patch("builtins.print"),
    ):
        p.main(src, None if direct else extra, sw, b, output)
        save.assert_called_once()
        return save.call_args.args[1]


class Panel(unittest.TestCase):
    def test_cli_timeout_is_never_an_answer(self):
        from scale316 import read_decision

        marker = b"--- CTL decision ---\n"
        suffix = "エラー: timeout\n".encode()
        body = b'{"status":"timeout","formula_value":null}\n'
        self.assertEqual(
            read_decision(body + suffix, marker + body, 1)["status"], "timeout"
        )
        for raw, log, code in [
            (body + suffix, marker + body, 0),
            (body + suffix, b"", 1),
            (body + suffix, marker + marker + body, 1),
            (body + suffix, marker + body + b" ", 1),
            (body + b"extra" + suffix, marker + body, 1),
            (body + suffix + b"extra", marker + body, 1),
            (
                body.replace(b"null", b"false") + suffix,
                marker + body.replace(b"null", b"false"),
                1,
            ),
            (
                body.replace(b"timeout", b"completed") + suffix,
                marker + body.replace(b"timeout", b"completed"),
                1,
            ),
        ]:
            with self.assertRaises(ValueError):
                read_decision(raw, log, code)

    def test_snapshot(self):
        d = interim()
        check(d)
        with self.assertRaises(ValueError):
            check(d, complete=True)
        self.assertEqual(sum(len(r["supplement"]) for r in d["rows"].values()), 11)
        self.assertEqual(len(pair(d["rows"], "grouped", "single")), 16)
        self.assertEqual(len(pair(d["rows"], "full", "compact")), 4)
        text = render(d)
        self.assertIn("|16/20|16|", text)
        self.assertIn("|4/20|116|", text)
        self.assertIn("|0/4|—|—|", text)
        self.assertIn("|1091.893|", text)
        self.assertIn("|197.432|", text)
        self.assertIn(text, (Path(__file__).with_name("README.md")).read_text())

    def test_pending_and_unknown(self):
        out = finalized()
        check(out, complete=True)
        self.assertEqual(out["counts"]["full/timeout"], 16)
        self.assertEqual(len(pair(out["rows"], "full", "compact")), 4)
        one = out["rows"]["48-wide-K"]["single"]
        one.update(unknown="no-log")
        for key in ("solver_log", "domain", "query"):
            del one[key]
        out["counts"] = p.recount(out, emit=False)
        check(out, complete=True)
        self.assertIn("single/no-log 1件", render(out))
        one["reachable"] = False
        with self.assertRaises(ValueError):
            check(out)

    def test_fresh_and_legacy(self):
        for direct in (False, True):
            out = collected(direct)
            check(out, complete=True, direct=direct)
            with self.assertRaises(ValueError):
                check(out, direct=not direct)
            with self.assertRaises(ValueError):
                collected(direct, True)

    def test_later_snapshots_and_pair_exclusion(self):
        d = interim()
        for k, row in d["rows"].items():
            for m in p.ALL_MODES:
                if row[m].get("pending"):
                    row[m] = deepcopy(d["rows"]["10-chain-" + k[-1]][m])
                    if m == "full":
                        row[m]["model"] = row[m]["probe"] = p.sha(k.encode())
        d["counts"] = p.recount(d, emit=False)
        check(d, complete=True)
        self.assertIn("|20/20|580|", render(d))
        d["rows"]["48-wide-K"]["full"] = {"pending": True, "started": True}
        d["counts"] = p.recount(d, emit=False)
        check(d)
        self.assertIn("|19/20|551|", render(d))
        self.assertIn("|20/20|20|", render(d))

    def test_no_common_answers(self):
        fresh = collected(True)
        for row in fresh["rows"].values():
            row["full"] = {"pending": True, "started": False}
        fresh["counts"] = p.recount(fresh, direct=True, emit=False)
        check(fresh, direct=True)
        self.assertIn("|29|full|0|0|20|0|—|—|", render(fresh))
        self.assertIn("|全体|0/20|—|—|", render(fresh))
        with self.assertRaises(ValueError):
            check(fresh, True, True)

    def test_invalid_records(self):
        for mode, fields in [
            ("grouped", {"reachable": 1}),
            ("single", {"query": None}),
            ("single", {"domain": 2000}),
            ("grouped", {"timeout": True}),
            ("full", {"exit": 1}),
            ("full", {"unknown": "timeout"}),
            ("compact", {"errors": ["changed"]}),
            ("grouped", {"log": "Z" * 64}),
            ("single", {"domain": float("nan")}),
            ("compact", {"order_check_ms": -1}),
            ("full", {"answers": {}}),
            ("compact", {"model": "0" * 64}),
            ("grouped", {"rss_bytes": 0}),
            ("single", {"elapsed_ms": 0}),
            ("full", {"pending": True, "started": True}),
            ("grouped", {"cmd": ["unexpected"]}),
            ("single", {"elapsed_ms": 1234}),
        ]:
            with self.subTest(mode=mode, fields=fields), self.assertRaises(ValueError):
                d = interim()
                d["rows"]["10-chain-K"][mode].update(fields)
                check(d)

    def test_relabel_and_loss(self):
        for name in ("options", "order", "vars", "supplement", "probe", "expr"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                d = interim()
                d["rows"]["10-chain-K"][name] = "tampered"
                check(d)
        d = interim()
        d["rows"]["40-wide-K"]["full"]["elapsed_ms"] = 0
        with self.assertRaises(ValueError):
            check(d)
        d = interim()
        d["counts"]["single/answered"] = 15
        with self.assertRaises(ValueError):
            check(d)
        d = interim()
        del d["rows"]["48-wide-R"]
        with self.assertRaises(ValueError):
            check(d)


if __name__ == "__main__":
    unittest.main()
