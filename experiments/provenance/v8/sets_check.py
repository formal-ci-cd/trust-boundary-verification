"""Observe all four file masks in separate NuSMV reachability queries."""

import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

from verify import check, read, run_process, sha, solve

# isort: split
from long_order import pack
from records import data, distribution
from study import decode, request

PIN = "c121701d4f8ebed13f5345532c1c2a4271c02b3179cd9d63c279926f91ded276"
ENGINES = ["bdd", "sat"]
NAMES = ["ready", "mask0", "mask1", "mask2", "mask3", "inconsistent"]


def compile_input(binary, row, d):
    d.mkdir()
    (d / "test.yml").write_text(row["yaml"])
    (d / "opts.json").write_text(
        json.dumps(
            {
                "operation_outcome": True,
                "cache_inventory_complete": True,
                "runs": [
                    {
                        "run": "run0",
                        "event": "push",
                        "base_branch": "main",
                        "default_branch": "main",
                    }
                ],
            }
        )
    )
    p = run_process(
        [
            binary,
            "compile",
            "test.yml",
            "--scenario",
            "opts.json",
            "--trace-object-receipts",
            "--output",
            "base.smv",
        ],
        d,
        d / "build.log",
    )
    check(p["exit"] == 0, "translation")
    m = read(d / "base.smv.map.json")
    jobs = {v["id"]: i for i, v in enumerate(m["ir"]["jobs"])}
    n = len(row["word"])
    check(len(jobs) == n + 1 and len(m["objects"]) == n, "shape")
    last = jobs["part" + str(9 - n)]
    guards = [f"pc_j{last} = s1"]
    for i, medium in enumerate(row["word"]):
        owner, reader = [jobs["part" + str(9 - v)] for v in (i, i + 1)]
        [obj] = [o for o in m["objects"] if o["job"] == owner and o["name"] == f"piece-{i}"]
        check(obj["cache"] == (medium == "C"), "medium")
        [receipt] = [
            r
            for r in m["object_receipts"]
            if r["object"] == obj["id"] and r["job"] == reader and r["step"] == 0
        ]
        guards.extend([receipt["received"], obj["id"]])
    files = [f"file_j{last}_v" + ("/workspace/box/" + leaf).encode().hex() for leaf in row["names"]]
    check(
        all(f in m["variables"] and f + "_shared" in m["variables"] for f in files),
        "missing observables",
    )
    q = {"ready": " & ".join(guards)}
    for val in range(4):
        q["mask" + str(val)] = "test_ready & " + " & ".join(
            ("" if val & (1 << i) else "!") + name for i, name in enumerate(files)
        )
    q["inconsistent"] = (
        "test_ready & (" + " | ".join(f"({name} xor {name}_shared)" for name in files) + ")"
    )
    check(list(q) == NAMES, "query order")
    (d / "test.smv").write_text(
        (d / "base.smv").read_text()
        + "\nDEFINE\n"
        + "".join(f"  test_{k} := {v};\n" for k, v in q.items())
    )


def expected(row):
    return dict(
        ready=True, **{f"mask{i}": i in row["expect"] for i in range(4)}, inconsistent=False
    )


def controls(binary, rows, d):
    d.mkdir()
    counts = Counter()
    for i, row in enumerate(rows):
        if row["family"] not in ("A-0-0", "C-1-0", "AC-0-1", "CA-1-0"):
            continue
        root = d / str(i)
        compile_input(binary, row, root)
        answers = []
        for method in ENGINES:
            result = solve(root, method, NAMES)
            check("answers" in result, method)
            answers.append(result["answers"])
        check(answers[0] == answers[1], "solver disagreement")
        counts[answers[0] == expected(row)] += 1
    print(counts)


def prepare(binary, rows, d):
    d.mkdir()
    raw = d / "models"
    raw.mkdir()
    work = []
    for i, row in enumerate(rows):
        compile_input(binary, row, raw / str(i))
        work.append(raw / str(i) / "test.smv")
    for method in ENGINES:
        wd = d / method
        wd.mkdir()
        outputs = []
        for i, path in enumerate(work):
            out = wd / f"{i}.smv"
            shutil.copyfile(path, out)
            outputs.append(out)
        ids = sorted(range(len(rows)), key=lambda i: -outputs[i].stat().st_size)
        (wd / "order").write_text("".join(f"{i}\n" for i in ids))
        (wd / "commands").write_bytes(request(method, NAMES).replace(b"test.smv", b"model.smv"))
        pack(wd, [wd / "order", wd / "commands", *outputs])
    (d / "identity.json").write_text(
        json.dumps({"pins": [sha(p) for p in work], "binary": sha(binary), "design": PIN})
    )


def finish(rows, d):
    check(len(rows) == 260 and read(d / "identity.json")["design"] == PIN, "cohort")
    audit = defaultdict(dict)
    speed = {}
    for method in ENGINES:
        wd = d / method
        ids = list(map(int, (wd / "order").read_text().split()))
        check(sorted(ids) == list(range(260)), "incomplete")
        inputs = [wd / "order", wd / "commands", *[wd / f"{i}.smv" for i in range(260)]]
        check(
            inputs[1].read_bytes() == request(method, NAMES).replace(b"test.smv", b"model.smv"),
            "formulas",
        )
        check(
            (wd / "SHA256SUMS").read_text()
            == "".join(sha(f) + "  " + f.name + "\n" for f in inputs),
            "manifest",
        )
        times = []
        for i, raw, metric in data(wd, ids):
            f = d / "models" / str(i)
            check(
                (f / "test.yml").read_text() == rows[i]["yaml"]
                and sha(f / "test.smv")
                == sha(wd / f"{i}.smv")
                == read(d / "identity.json")["pins"][i],
                "model",
            )
            audit[i][method] = metric
            if metric["exit"]:
                continue
            try:
                obs = decode(raw, NAMES)
            except ValueError as e:
                metric["error"] = str(e)
                continue
            metric["answers"] = obs
            times.append(metric["elapsed_ms"])
        speed[method] = distribution(times)
    counters = Counter()
    totals = Counter()
    measures = defaultdict(dict)
    for i, items in audit.items():
        row = rows[i]
        a, b = [items[m].get("answers") for m in ENGINES]
        if not a or not b:
            status = "unknown"
        elif a != b:
            status = "different"
        elif not a["ready"]:
            status = "vacuous"
        else:
            status = "match" if a == expected(row) else "mismatch"
            measures[row["family"]][row["mask"]] = {n for n in range(4) if a[f"mask{n}"]}
            counters["inconsistent"] += int(a["inconsistent"])
        counters[status] += 1
        items["status"] = status
    for family in {r["family"] for r in rows}:
        observations = measures[family]
        if set(observations) != {None, 0, 1, 2, 3}:
            totals["incomplete"] += 1
            continue
        concrete = set.union(*(observations[i] for i in range(4)))
        abstract = observations[None]
        totals["missing"] += int(bool(concrete - abstract))
        totals["extra"] += int(bool(abstract - concrete))
        totals["equal"] += int(abstract == concrete)
    result = {"cases": counters, "families": totals, "elapsed_ms": speed, "design": PIN}
    (d / "details.json").write_text(json.dumps(audit, indent=2))
    (d / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result)


if __name__ == "__main__":
    mode = sys.argv[1]
    index, d = map(Path, sys.argv[2:4])
    check(sha(index) == PIN, "design")
    if mode == "finish":
        finish(read(index), d)
    else:
        {"prepare": prepare, "control": controls}[mode](Path(sys.argv[4]).resolve(), read(index), d)
