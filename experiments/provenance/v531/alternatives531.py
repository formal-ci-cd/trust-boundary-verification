"""Follow-up partition of same-repository terminal outcomes, after seeing 'other'."""

import sys
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from check531 import OBS, D, queries, verify_probe
from observe531 import digest, encode, need, read_file


def variants(tag, orig):
    yield "observed", orig
    if tag == "parallel":
        changed = deepcopy(orig)
        changed.update(
            remaining=["left@1"],
            deleted=["right@1"],
            downloads={"note": "left@1"},
            markers={"note": "NOTE-L"},
        )
        yield "other_generation", changed
    losers = (
        {"left": "right@1", "right": "left@1"}
        if tag == "parallel"
        else {"send": "send@1"}
    )
    for loser, survivor in losers.items():
        changed = deepcopy(orig)
        changed.update(
            remaining=[survivor],
            deleted=[],
            downloads={},
            markers={},
            receiver="skipped",
            source="failure",
            linked_by_run_id=False,
        )
        changed["jobs"]["collect"] = {"status": "skipped", "steps": []}
        job = changed["jobs"][loser]
        job["status"] = "failure"
        job["steps"][-1] = {"conclusion": "failure"}
        yield loser + "_failed", changed


def formula(tag, m, o):
    parts = {k: queries(m, row, tag)["joint"] for k, row in variants(tag, o)}
    terminal = queries(m, o, tag)["terminal"]
    overlap = " | ".join(f"({a} & {b})" for a, b in combinations(parts.values(), 2))
    return {
        **parts,
        "outside": f"({terminal} & !(" + " | ".join(parts.values()) + "))",
        "overlap": f"({overlap})",
    }


def work(base, dest, b):
    dest.mkdir()
    obs = read_file(OBS)["pairs"]
    fixed = read_file(base / "records.json")
    data = {}
    for tag in ("parallel", "overwrite"):
        for forced in (0, 1):
            name = tag + ("-delete" if forced else "-free") + "-same"
            directory = base / name
            p = dest / name
            p.mkdir()
            m = read_file(directory / "pair.smv.map.json")
            orig = (directory / "pair.smv").read_bytes()
            row = fixed["rows"][f"{tag}-{forced}-0"]
            need(
                digest(orig) == row["smv"]
                and fixed["compiler"] == digest(b.read_bytes()),
                name,
            )
            q = formula(tag, m, obs[tag])
            need(q["observed"] == row["definitions"]["joint"], name)
            data[f"{tag}-{forced}-0"] = verify_probe(
                p, b, name, m, orig, q, row["settings"], True, row["diagnostics"]
            )
    (dest / "results.json").write_bytes(encode(data))


def check():
    fixed = read_file(D / "records.json")
    data = read_file(D / "alternatives.json")
    expected = {}
    for i in (0, 1):
        expected[f"parallel-{i}-0"] = {
            "observed": True,
            "other_generation": True,
            "left_failed": True,
            "right_failed": True,
        }
        expected[f"overwrite-{i}-0"] = {"observed": True, "send_failed": not i}
    need(data.keys() == expected.keys(), "cohort")
    for key, values in expected.items():
        row = data[key]
        old = fixed["rows"][key]
        need(
            all(
                row[k] == old[k]
                for k in (
                    "smv",
                    "settings",
                    "status",
                    "diagnostics",
                    "receipt_candidate",
                )
            ),
            key,
        )
        need(row["definitions"]["observed"] == old["definitions"]["joint"], key)
        need(
            any(v for k, v in values.items() if k != "observed")
            == old["positive"]["other"],
            key,
        )
        values.update(overlap=False, outside=False)
        need(
            row["positive"] == values and row["definitions"].keys() == values.keys(),
            key,
        )
        need(
            row["verification"]
            == {
                **old["verification"],
                "invariants": {
                    "AG !observed_" + k: not value for k, value in values.items()
                },
            },
            key,
        )
    print(
        "4 terminal partitions, 20 properties, no remainder or overlap in this projection."
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        base, dest, b = map(Path, sys.argv[1:])
        work(base, dest, b.resolve())
    else:
        check()
