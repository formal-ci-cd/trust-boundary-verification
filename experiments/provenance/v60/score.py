"""Recompute each result by model and mode, keeping controls separate from the main claim."""

from collections import Counter
from pathlib import Path
import hashlib
import json
import sys

D = Path(__file__).resolve().parent


def require(x, k):
    if not x:
        raise ValueError(k)


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def retry(x):
    return x["timeout"] or x.get("status") == "timeout"


def sort_results(records):
    score = {}
    for mode in ("control", "sat", "deep", "bdd"):
        group = {k: r[mode] for k, r in records.items()}
        c = Counter()
        verified = Counter()
        distances = Counter()
        for k, r in group.items():
            expected = "reach" if mode == "control" else records[k]["expected"]
            if r["answer"] != "unknown":
                require(
                    r["answer"] == expected and not retry(r) and not r["exit"],
                    "adopt " + k,
                )
                c[r["answer"]] += 1
                if records[k]["control"]["answer"] == "reach":
                    verified[r["answer"]] += 1
                if r["answer"] == "reachable":
                    gap = r["transitions"] - records[k]["n"] - 7
                    require(gap >= 0, k)
                    distances[gap] += 1
            else:
                c["timeout" if retry(r) else r.get("status", "unknown")] += 1
        score[mode] = dict(
            counts=c,
            with_control=verified,
            extra_transitions=distances,
            peak_mib=max(r["rss_bytes"] for r in group.values()) / 2**20,
            max_elapsed_s=max(r["elapsed_ms"] for r in group.values()) / 1000,
        )
    return score


def main(dest):
    p = D / "xeon-first.json"
    start = read(p)
    second = read(D / "xeon-hour.json")
    require(
        sha(p) == second["prior"]
        and start["step_limit"] == 259
        and not start["mismatches"],
        "source",
    )
    rows = start["records"]
    require(
        len(rows) == 52 and all(not r["compile"]["exit"] for r in rows.values()),
        "build",
    )
    report = {"initial": sort_results(rows)}
    for host in ("xeon", "ml"):
        original = read(D.parent / "v59" / (host + "-first.json"))["records"]
        require(rows.keys() == original.keys(), "inputs")
        compared = 0
        for k, x in original.items():
            r = rows[k]
            require(x["input"] == r["input"], k)
            if x["compile"]["exit"]:
                require("model" not in x and x["n"] >= 64, "limit")
                continue
            require(
                (x["model"], x["mapping"]) == (r["model"], r["mapping"]),
                "different generation " + k,
            )
            for mode in ("control", "sat", "deep", "bdd"):
                require(
                    x[mode]["answer"] == r[mode]["answer"]
                    or "unknown" in [x[mode]["answer"], r[mode]["answer"]],
                    "changed answer " + k,
                )
            compared += 1
        require(compared == 32, host)
    report["old_accepted"] = 32
    retryset = {
        f"{k}/{m}"
        for k, r in rows.items()
        for m in ("control", "deep", "bdd")
        if retry(r[m])
    }
    require(retryset == set(second["rows"]), "retry set")
    controls = {k for k, r in rows.items() if r["control"]["answer"] == "unknown"}
    full = read(D.parent / "v65/summary.json")
    coi = read(D.parent / "v63/summary.json")
    require(
        set(full["rows"]) == controls and full["source"] == coi["source"] == sha(p),
        "BDD controls",
    )
    require(
        {k + "/joint" for k in controls}
        | {
            k + "/target"
            for k, r in rows.items()
            if r["n"] == 256 and r["bdd"]["answer"] == "unknown"
        }
        == set(coi["rows"]),
        "COI set",
    )
    for k in controls:
        normal = full["rows"][k]
        reduced = coi["rows"][k + "/joint"]
        require(
            normal["model"] == reduced["model"]
            and all(
                r["result"] in ("reach", "unknown", "timeout", "error")
                for r in [normal, reduced]
            ),
            "model or outcome",
        )
    for name, r in second["rows"].items():
        k, mode = name.split("/")
        if mode != "control":
            require(rows[k][mode]["bound"] == r["bound"], "bound")
        rows[k][mode] = r
    report.update(retries=len(retryset), after=sort_results(rows))
    fixed = read(D.parent / "v62/summary.json")
    require(fixed["source"] == sha(p) and not fixed["mismatches"], "bounded study")
    require(
        set(fixed["records"])
        == {
            f"{k}/{q}/{n}"
            for k in rows
            for q in ("v16_joint", "l2_target")
            for n in (6, 7)
        },
        "bound grid",
    )
    by = Counter()
    for label, r in fixed["records"].items():
        k, q, n = label.split("/")
        require(r["depth"] == int(n) + rows[k]["n"], "depth")
        expected = (
            "witness"
            if n == "7" and (q == "v16_joint" or not rows[k]["replace"])
            else "no-witness-at-bound"
        )
        require(
            r["expected"] == expected
            and r["result"] in (expected, "timeout", "unknown", "error"),
            "expectation",
        )
        by[q + "/" + n + "/" + r["result"]] += 1
    combined = Counter()
    without_prerequisite_bdd = Counter()
    for k, r in rows.items():
        has = lambda term: (
            fixed["records"][k + "/" + term + "/7"]["result"] == "witness"
        )
        premise = r["control"]["answer"] == "reach" or has("v16_joint")
        direct = {r[m]["answer"] for m in ("sat", "deep", "bdd")} - {"unknown"}
        if has("l2_target"):
            direct.add("reachable")
        require(len(direct) <= 1, "contradiction")
        label = next(iter(direct), "unknown")
        without_prerequisite_bdd[
            ("checked" if premise else "pending") + "/" + label
        ] += 1
        premise = premise or (k in controls and full["rows"][k]["result"] == "reach")
        combined[("checked" if premise else "pending") + "/" + label] += 1
    report.update(
        bounded=by, before_bdd_control=without_prerequisite_bdd, combined=combined
    )
    with dest.open("x") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    print(combined)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
