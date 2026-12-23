"""Reconcile each answer before combining repetitions. Timeouts are not negatives."""

import sys
from pathlib import Path
from statistics import median

from order263 import PIN, design, encode, read, require, select, sha

P = Path(__file__).resolve().parent
V = P.parent


def account(ref, rows, tag):
    complete = {}
    missing = []
    for k, r in rows.items():
        if "answers" in r:
            require("unknown" not in r and r["answers"] == ref[k]["expected"], (tag, k))
            require(
                all(type(x) is bool for x in r["answers"].values()), (tag, k, "type")
            )
            complete[k] = r["answers"]
        else:
            missing.append((k, r["unknown"]))
    print(
        tag,
        "answered",
        len(complete),
        "unknown",
        len(missing),
        "max rss MiB",
        round(max(r["rss"] for r in rows.values()) / 2**20, 2),
    )
    return complete


def compare(longer=None):
    ref = design()
    a = read((V / "v262/results.json").read_bytes())
    b = read((P / "results.json").read_bytes())
    p = read((P / "pilot.json").read_bytes())
    require(
        a["pin"] == b["pin"] == p["pin"] == sha(encode(ref)) == PIN
        and a["meta"] == b["meta"] == p["meta"],
        "versions",
    )
    require(
        a["no_forward"] and b["chosen"] == p["chosen"] == select(p["groups"]) == "skip",
        "options",
    )
    original = a["rows"]
    ordered = b["groups"]["skip"]
    excluded = p["groups"]["skip"]
    require(
        ref.keys() == original.keys() == ordered.keys() and len(excluded) == 6,
        "inventory",
    )
    for k, r in original.items():
        require(
            all(r[t] == ordered[k][t] for t in ("probe", "model"))
            and r["limit"] == 420
            and ordered[k]["limit"] == 240,
            k,
        )
        if k in excluded:
            require(
                all(
                    ordered[k][t] == excluded[k][t] for t in ("model", "probe", "order")
                ),
                k,
            )
    x = account(ref, original, "dynamic")
    y = account(ref, ordered, "job")
    shared = x.keys() & y.keys()
    require(all(x[k] == y[k] for k in shared), "different")
    measured = shared - excluded.keys()
    ratios = [original[k]["ms"] / ordered[k]["ms"] for k in measured]
    print(
        "common",
        len(shared),
        "excluding pilot",
        len(ratios),
        "median query ratio",
        round(median(ratios), 3),
        "shorter",
        sum(v > 1 for v in ratios),
    )
    combined = x | y
    if longer:
        ext = read(longer.read_bytes())
        subset = {
            k
            for k, r in ref.items()
            if r["args"][2] and sum(r["args"][:2]) >= 9 and r["args"][1] >= 2
        }
        require(
            ext["meta"] == a["meta"]
            and ext["pin"] == PIN
            and ext["rows"].keys() == subset
            and len(subset) == 15,
            "extended",
        )
        for k, r in ext["rows"].items():
            require(
                240 < r["limit"] <= 2400
                and all(ordered[k][t] == r[t] for t in ("probe", "model", "order")),
                k,
            )
        z = account(ref, ext["rows"], "longer")
        require(all(combined[k] == z[k] for k in combined.keys() & z.keys()), "recheck")
        print("added", len(z.keys() - combined.keys()))
        combined.update(z)
    traces = read((V / "v264/results.json").read_bytes())
    require(
        traces["pin"] == PIN and all(traces[t] == a["meta"][t] for t in a["meta"]),
        "trace version",
    )
    for k, r in traces["rows"].items():
        left, right = r["keep"], r["replace"]
        require(
            r["model"] == ordered[k]["model"]
            and left["state"] == right["state"]
            and left["actors"] == right["actors"]
            and left["prefix"] == right["prefix"]
            and left["owner"] == left["target"] == right["target"] != right["owner"]
            and ref[k]["expected"]["c_branch"],
            k,
        )
    require(len(traces["rows"]) == 25, "traces")
    for tag in ("atomic", "split"):
        rows = [r for k, r in combined.items() if k.endswith(tag)]
        print(
            tag,
            len(rows),
            {
                name: sum(r[name] for r in rows)
                for name in ("restore", "c_branch", "d_branch")
            },
        )
    print("unanswered CTL", sorted(ref.keys() - combined.keys()))
    return combined


if __name__ == "__main__":
    compare(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
