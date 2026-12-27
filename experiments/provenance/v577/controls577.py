"""Intentionally damage inert model copies; never mutate an input or the compiler."""

import copy
import json
import shutil

from checker577 import (
    D,
    Path,
    bind,
    bridge,
    conditions,
    encode,
    need,
    project,
    sha,
    verify,
)
from frontend577 import decode

BASE = "family-once-success-11111"
RACE = "new-race-01000"
UNKNOWN = "fork-unknown-base"


def swap(raw, k, v):
    need(raw.count(k) == 1, k)
    return raw.replace(k, v)


def controls(work):
    solver = Path(shutil.which("NuSMV")).resolve()
    results = {}
    for name, tag in [(BASE, "base"), (RACE, "pair"), (UNKNOWN, "frozen")]:
        p = work / name
        raw = (p / "pair.smv").read_bytes()
        meta = json.loads((p / "pair.smv.map.json").read_bytes())
        graphs = json.loads((p / "ref.json").read_bytes())
        labels, edges, roots = project(graphs)
        cfg = graphs[0][0]
        extra, expected = conditions(labels, edges, roots)
        if tag == "base":
            wrong = copy.deepcopy(meta)
            wrong["object_receipts"][0]["step"] += 1
            for k, m, b in (
                ("map", wrong, raw),
                (
                    "property",
                    meta,
                    swap(
                        raw, b"AG !pr_artifact_boundary;", b"AG pr_artifact_boundary;"
                    ),
                ),
            ):
                try:
                    bind(cfg, b, m)
                except ValueError:
                    results[k] = "rejected"
                else:
                    raise ValueError("binding accepted")
            trials = {
                "late_start": swap(
                    raw, b"init(pc_j0) := waiting", b"init(pc_j0) := s0"
                ),
                "no_advance": raw + b"\nTRANS !(actor = 1 & pc_j0 = s0)\n",
                "no_idle": raw + b"\nTRANS (pc_j0 = waiting) -> (actor = 1)\n",
                "premature": swap(
                    raw,
                    b"init(object_receipt_0_pr_restored) := FALSE",
                    b"init(object_receipt_0_pr_restored) := TRUE",
                ),
                "hidden": swap(
                    raw, b"FROZENVAR\n", b"FROZENVAR\n  blocked : boolean;\n"
                )
                + b"\nTRANS !(blocked & actor = 1 & pc_j0 = s0)\n",
                "no_source": swap(
                    raw,
                    b"pr_placement_context := (",
                    b"pr_placement_context := FALSE & (",
                ),
            }
            trials["shortcut"] = swap(
                raw,
                b"next(pc_j0) := case\n",
                b"next(pc_j0) := case\n    pc_j0 = waiting & actor = 0 : s1;\n",
            )
            errors = {
                "empty": raw + b"\nINIT FALSE\n",
                "deadlock": raw + b"\nTRANS pc_j0 != s0\n",
                "undefined": raw
                + b"\nDEFINE test_invalid := undeclared_atom;\nTRANS test_invalid\n",
            }
            for k, m in errors.items():
                try:
                    verify(solver, p, m, extra, k)
                except ValueError:
                    log = (p / (k + ".log")).read_bytes() + (
                        p / (k + ".err")
                    ).read_bytes()
                    needle = {
                        "empty": b"initial state",
                        "deadlock": b"not total",
                        "undefined": b"undefined",
                    }[k]
                    need(
                        needle in log.lower()
                        or (k == "empty" and b"FALSE  is true" in log),
                        k,
                    )
                    results[k] = "rejected"
                else:
                    raise ValueError("incorrect answer admitted: " + k)
        elif tag == "pair":
            rhs = next(
                x
                for x in raw.splitlines()
                if x.startswith(b"  pr_artifact_boundary :=")
            )
            flipped = (
                rhs.replace(b"receipt_0_", b"receipt_x_")
                .replace(b"receipt_1_", b"receipt_0_")
                .replace(b"receipt_x_", b"receipt_1_")
            )
            need(rhs != flipped, "different sources")
            trials = {
                "wrong_generation": swap(raw, rhs, flipped),
                "ignore_sender": swap(
                    raw,
                    rhs,
                    b"  pr_artifact_boundary := pr_object_restored_contents_write;",
                ),
            }
        else:
            symbol = next(x for x in labels[0] if x.startswith("unknown_"))
            trials = {"missing_init": raw + b"\nINIT " + symbol.encode() + b"\n"}
        for k, m in trials.items():
            probe, actual = verify(solver, p, m, extra, k)
            need(actual.keys() == expected.keys(), "lost answer")
            diff = [q for q, v in expected.items() if actual[q] is not v]
            need(diff, "missed mutation " + k)
            results[k] = {
                "probe": probe,
                "answers": sha(encode(actual)),
                "differences": len(diff),
                "main_changed": "AG !pr_artifact_boundary" in diff,
                "first": diff[0],
            }
    for k in ("wrong_generation", "ignore_sender", "no_idle", "hidden", "missing_init"):
        need(not results[k]["main_changed"], "main answer expected stable " + k)
    need(
        results["hidden"]["differences"] == 1
        and " -> EX " in results["hidden"]["first"],
        "expected only missing successor",
    )
    return results


def malformed(work):
    p = work / BASE
    a, b, scenario = [
        (p / n).read_bytes() for n in ("source.yml", "reader.yml", "settings.json")
    ]
    trials = [
        (a + b"---\na: b\n", b, scenario),
        (a + b"jobs: {}\n", b, scenario),
        (a + b"key: &x foo\n", b, scenario),
        (a + b"extra: true\n", b, scenario),
        (a.replace(b"echo alpha", b"make"), b, scenario),
        (a.replace(b"upload-artifact@", b"upload-artifact@new"), b, scenario),
        (a.replace(b"path: note.txt", b"path: '*.txt'"), b, scenario),
        (a, b.replace(b"workflow_run.id", b"run_id"), scenario),
        (a, b.replace(b"Notebook", b"Other"), scenario),
        (a, b.replace(b"actions: read", b"actions: write"), scenario),
        (a, b, scenario.replace(b'"fork":true', b'"fork":0')),
        (a, b, scenario.replace(b'"fork":true', b'"fork":true,"fork":true')),
        (
            a,
            b,
            scenario.replace(b'"operation_outcome":true', b'"operation_outcome":false'),
        ),
    ]
    with bridge(["ruby", D / "yaml577.rb"]) as parse:
        for i, (x, y, s) in enumerate(trials):
            need((x, y, s) != (a, b, scenario), "control")
            try:
                decode(parse([x.decode(), y.decode()]), s)
            except ValueError:
                continue
            raise ValueError("bad source admitted " + str(i))
    return len(trials)


if __name__ == "__main__":
    import sys

    w = Path(sys.argv[1]).resolve()
    print(encode({"model": controls(w), "input_rejected": malformed(w)}).decode())
