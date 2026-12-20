"""Derive input counts, not invocation counts, retaining unobservable and unresolved cases."""

from pathlib import Path
import sys, csv
from collections import Counter
from receipt77 import V, cases, read, require, digest, emit
from supplement import merge


def stats(rows):
    return dict(
        runs=len(rows),
        timeouts=sum(bool(r["timeout"]) for r in rows),
        errors=sum(bool(r["exit"]) and not r["timeout"] for r in rows),
        max_rss_bytes=max((r["rss"] for r in rows), default=0),
        total_ms=round(sum(r["ms"] for r in rows), 1),
    )


def main(root, d):
    co, work = cases(root)
    require(co == read(d / "cohort.json"), "cohort")
    stages = ["sat", "backward", "induction", "short", "free", "retry"]
    base = merge(d, work, stages[:2])
    combined = merge(d, work, stages)
    guards = read(d / "guards.json")
    require(guards.keys() == work.keys() and all(guards.values()), "latches")
    out = {
        "solver": read(V / "v76/summary.json")["solver"],
        "compiler": read(V / "v76/summary.json")["compiler"],
        "unique": len(work),
        "certified": sum(guards.values()),
        "modes": {},
        "cost": {},
        "evidence": {},
    }
    for phase in stages + ["read-sat", "read-backward", "read-short"]:
        rows = read(d / (phase + ".json"))
        out["cost"][phase] = stats(
            [r for l in rows.values() for r in l]
            if phase in ("short", "free", "read-short")
            else list(rows.values())
        )
    for mode, rows in co.items():
        table = {}
        require(
            digest(root / "inputs.csv") == read(V / "v76/oss.json")["inputs"], "inputs"
        )
        with (root / "inputs.csv").open() as f:
            coverage = {r["key"]: r[mode] for r in csv.DictReader(f)}
        for label, answer in [("initial_run", base), ("final", combined)]:
            c = Counter()
            for k, r in rows.items():
                a = answer[r["alias"]]
                require(
                    a["inconsistent"] != "reach" and a.get("detached") != "reach",
                    "observation error",
                )
                require(
                    not (a.get("member") == "reach" and a["receipt"] == "unreachable"),
                    "member error",
                )
                for term, status in a.items():
                    c[term + "/" + status] += 1
            table[label] = dict(c)
        table["by_coverage"] = dict(
            Counter(
                coverage[k] + "/" + combined[r["alias"]]["receipt"]
                for k, r in rows.items()
            )
        )
        table["by_material"] = dict(
            Counter(
                r["material"] + "/" + combined[r["alias"]]["receipt"]
                for k, r in rows.items()
            )
        )
        table["by_medium"] = dict(
            Counter(
                r["media"] + "/" + combined[r["alias"]]["receipt"]
                for k, r in rows.items()
            )
        )
        table["by_group"] = dict(
            Counter(
                k.split("-")[0] + "/" + combined[r["alias"]]["receipt"]
                for k, r in rows.items()
            )
        )
        table["inputs"] = len(rows)
        table["max_per_input"] = max(r["objects"] for r in rows.values())
        table["objects"] = sum(r["objects"] for r in rows.values())
        table["members"] = sum(r["members"] for r in rows.values())
        table["named"] = sum(bool(r["members"]) for r in rows.values())
        table["common_external"] = dict(
            Counter(
                combined[r["alias"]]["receipt"]
                + "/"
                + combined[co["external"][k]["alias"]]["receipt"]
                for k, r in rows.items()
                if k in co["external"]
            )
        )
        out["modes"][mode] = table
        print(mode, len(rows), table["final"])
    sites = read(d / "sites.json")
    require(sites.keys() == co["external"].keys(), "site coverage")
    out["site_inputs"] = dict(
        Counter(k for r in sites.values() for k, v in r["counts"].items() if v)
    )
    out["site_totals"] = dict(
        sum((Counter(r["counts"]) for r in sites.values()), Counter())
    )
    out["paths"] = read(d / "paths.json")
    answers = {k: r["answer"] for k, r in read(d / "read-sat.json").items()}
    require(answers.keys() == sites.keys(), "read coverage")
    for name in ["read-backward", "read-short"]:
        for k, r in read(d / (name + ".json")).items():
            extra = (
                r["answer"]
                if name == "read-backward"
                else {
                    q: "reach"
                    for v in r
                    for q, t in v["depths"].items()
                    if t is not None
                }
            )
            for q, status in extra.items():
                if status == "unknown":
                    continue
                require(answers[k][q] in ("unknown", status), "read conflict")
                answers[k][q] = status
    out["shared"] = dict(
        Counter(r["choice"] + "/" + r["decline"] for r in answers.values())
    )
    out["explicit"] = dict(
        Counter(r["explicit"] for r in answers.values() if "explicit" in r)
    )
    tag = read(d / "marked.json")
    require(
        tag.keys() == {k for k, r in sites.items() if r["counts"]["members"]}, "named"
    )
    out["marked"] = dict(
        Counter(
            "/".join(
                r.get("answer", {}).get(q, "rejected")
                for q in ("member", "choice", "decline")
            )
            for r in tag.values()
        )
    )
    control = read(d / "calibration/results.json")
    require(len(control["rows"]) == 16, "validation")
    out["calibration"] = control
    for name in stages + [
        "cohort",
        "guards",
        "sites",
        "paths",
        "read-sat",
        "read-short",
        "read-backward",
        "members",
        "marked",
        "calibration/results",
    ]:
        out["evidence"][name] = digest(d / (name + ".json"))
    print("reads", out["shared"], out["explicit"], out["marked"])
    emit(d / "summary.json", out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
