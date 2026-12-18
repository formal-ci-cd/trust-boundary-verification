"""Compare pre-registered local color examples. All tools consume the same YAML bytes."""

import argparse
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

for mod in ["v18", "v6"]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / mod))
import assess
import named
import recipes
from cohort import digest, read, require, write
from contrast import inspect

PIN = "93b80d1d38f9858f7699b9f9815576bca403e362885a6e29daeaa2d8b278f96f"
SUITES = ["zizmor", "default", "broad"]


def paths(a, r):
    src = (
        a.root
        / "static/inputs"
        / str(int(r["early_overwrite"]))
        / r["id"]
        / ".github/workflows"
    )
    files = sorted(src.glob("*.yml"))
    require({p.name: digest(p) for p in files} == r["inputs"], "hash")
    return files


def queries(m):
    [e] = m["member_receipts"]
    [s] = m["received_reads"]["explicit"]
    [site] = [op for op in m["use_sites"] if op["symbol"] == s["site"]]
    require(
        site["job"] == e["job"] == 1
        and site["file"] == e["destination"] == "/workspace/store/color.txt"
        and site["step"] > e["step"],
        "location",
    )
    require(
        e["object"] == "object_0"
        and len(m["objects"]) == 1
        and not m["received_reads"]["opaque"],
        "scope",
    )
    require(
        m["lineage"]["require_untrusted"]
        and m["lineage"]["source"] == "object_0:color.txt",
        "source",
    )
    receipt = "(object_0 & " + e["received"] + ")"
    dirty = "(" + receipt + " & " + e["untrusted"] + ")"
    acquired = "(" + dirty + " & " + e["scoped_write"]["contents"] + ")"
    origin = "(" + dirty + " & " + s["member_read"] + ")"
    use = (
        "("
        + acquired
        + " & "
        + s["member_privileged_untrusted_read"]
        + " & "
        + site["scoped_write"]["contents"]
        + ")"
    )
    success = f"(outcome_j1_s{site['step']} = v73756363657373)"
    return {
        "initial": "TRUE",
        "save": "object_0",
        "receipt": receipt,
        "untrusted": dirty,
        "l1": acquired,
        "step_success": success,
        "receipt_success": f"({receipt} & {success})",
        "origin": origin,
        "l2": use,
        "l2_done": f"({use} & pc_j1 = done)",
    }


def trial(a, k, c):
    files = paths(a, c)
    dest = a.out / k
    model = dest / "model.smv"
    if not a.audit:
        dest.mkdir()
        cmd = [
            a.binary.resolve(),
            "compile",
            *[p.name for p in files],
            "--trace-lineage",
            "object_0:color.txt",
            "--lineage-require-untrusted",
            "--trace-write-scope",
            "contents",
            "--track-received-paths",
            "--output",
            model.resolve(),
        ]
        with (dest / "compile.log").open("xb") as f:
            status = subprocess.run(
                cmd, cwd=files[0].parent, stdout=f, stderr=f, check=False
            ).returncode
        if status:
            write(
                dest / "rejected.json",
                {"exit": status, "log": digest(dest / "compile.log")},
            )
    if (dest / "rejected.json").exists():
        rejected = read(dest / "rejected.json")
        require(
            rejected["exit"] and rejected["log"] == digest(dest / "compile.log"),
            "rejection",
        )
        return {"status": "rejected"}
    m = read(dest / "model.smv.map.json")
    q = queries(m)
    require(q.keys() == c["expect"].keys(), "observation")
    result = {
        "model": digest(model),
        "mapping": digest(dest / "model.smv.map.json"),
        "status": m["verdict"],
        "diagnostics": sorted({z["code"] for z in m["ir"]["diagnostics"]}),
    }
    for method in ["sat", "backward"]:
        path = dest / method
        if not a.audit:
            path.mkdir()
            write(path / "row.json", named.check(path, model, q, method, 24, 180, True))
        recipes.parse(
            (path / "commands").read_text(),
            q.keys(),
            24 if method == "sat" else 0,
            True,
        )
        result[method] = assess.verify_direct(path, model, q, True)
    print(k, flush=True)
    return result


def main(a):
    require(digest(a.root / "plan.json") == PIN, "design")
    plan = read(a.root / "plan.json")
    if not a.audit:
        a.out.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(
            zip(plan, pool.map(lambda k: trial(a, k, plan[k]), plan), strict=True)
        )
    if not a.audit:
        write(a.out / "rows.json", rows)
    require(rows == read(a.out / "rows.json"), "records")
    mismatches = []
    answers = Counter()
    for k, c in plan.items():
        r = rows[k]
        if r["status"] == "rejected":
            continue
        for prop, x in c["expect"].items():
            for method in ["sat", "backward"]:
                if x != r[method][prop]:
                    mismatches.append([k, prop, method, x, r[method][prop]])
            if r["sat"][prop] == r["backward"][prop] == "reach":
                answers[prop] += 1
    summary = {
        "design": PIN,
        "status": Counter(r["status"] for r in rows.values()),
        "reached": answers,
        "mismatch": mismatches,
    }
    if not a.audit:
        write(a.out / "summary.json", summary)
    require(summary == read(a.out / "summary.json"), "aggregate")
    print(answers, len(mismatches))
    if not a.compare:
        return
    src = a.root / "static"
    ziz = read(src / "zizmor.json")["runs"]
    require(len(ziz) == len(plan) == 96, "inputs")
    signals = {}
    for k, c in plan.items():
        require(not ziz[c["id"]]["status"], "scanner")
        signals[k] = {tool: inspect(src, c["id"], paths(a, c), tool) for tool in SUITES}
    by_pair = {}
    for pair in sorted({r["pair"] for r in plan.values()}):
        i, j = pair + "-a", pair + "-b"

        def score(key):
            x = rows[key]
            if (
                "sat" not in x
                or x["sat"] != x["backward"]
                or "unknown" in x["sat"].values()
                or x["sat"]["receipt_success"] != "reach"
            ):
                return "unknown"
            return x["sat"]["l2"]

        by_pair[pair] = {
            "medium": plan[i]["medium"],
            "l2": [score(i), score(j)],
            "same": {t: signals[i][t] == signals[j][t] for t in SUITES},
        }
    total = {
        "counts": Counter("/".join(p["l2"]) for p in by_pair.values()),
        "tools": {},
    }
    for tool in SUITES:
        total["tools"][tool] = {
            "identical_pairs": sum(p["same"][tool] for p in by_pair.values()),
            "with_alert": sum(bool(s[tool]) for s in signals.values()),
            "rules": Counter(r[0] for s in signals.values() for r in s[tool]),
            "same_despite_change": sum(
                p["same"][tool] and p["l2"] == ["reach", "unreachable"]
                for p in by_pair.values()
            ),
        }
    a.compare.mkdir()
    for name, items in [("signals", signals), ("pairs", by_pair), ("total", total)]:
        write(a.compare / (name + ".json"), items)
    print(total)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ["binary", "root", "out"]:
        parser.add_argument(name, type=Path)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--compare", type=Path)
    main(parser.parse_args())
