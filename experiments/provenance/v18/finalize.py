"""Rebuild neutral tables from the completed v18 evidence and fail on contradictions."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

import assess
import named
from cohort import digest, read, require, write


def raw_summary(direct, raw, chosen):
    raw_items = read(direct / "records.json")
    require(len(raw_items) == 1000, "baseline")
    counts = defaultdict(Counter)
    for r in raw_items:
        k = r["key"]
        if r.get("media"):
            for scope in ("all", k.split("-")[0]):
                for mode in ("free", "off"):
                    responses = raw[mode + "/" + k]
                    for probe, answer in responses.items():
                        require(
                            (answer["answer"] == "unknown") == (not answer["sources"]),
                            "source",
                        )
                        if probe != "explicit":
                            continue
                        require(r["explicit"] > 0, "no reader")
                    if mode == "free":
                        left = responses["choice"]["answer"]
                        right = responses["decline"]["answer"]
                        pair = left + "_" + right
                        counts[scope]["read_no_read_" + pair] += 1
                        counts[scope]["receipt_" + responses["receipt"]["answer"]] += 1
                        if left == "unreachable" and right == "unreachable":
                            counts[scope][
                                "neither_when_receipt_" + responses["receipt"]["answer"]
                            ] += 1
                        counts[scope]["with_explicit_site"] += int(r["explicit"] > 0)
                        counts[scope]["n"] += 1
            for probe in raw["off/" + k]:
                free = raw["free/" + k][probe]["answer"]
                off = raw["off/" + k][probe]["answer"]
                require(
                    (free, off) != ("unreachable", "reach"),
                    "forbidden subset contradiction",
                )
                chosen[probe][f"{free}_{off}"] += 1
    return counts


def group_by_input(plan, raw):
    reports = {}
    for group in ("original", "typed"):
        pool = {k: raw[k] for k in plan if plan[k]["folder"].startswith(group)}
        grouped = defaultdict(list)
        for k, r in pool.items():
            grouped[plan[k]["folder"]].append(r)

        def existential(rows, probe):
            values = {r[probe]["answer"] if probe in r else "no_site" for r in rows}
            if "reach" in values:
                return "reach"
            if "unknown" in values:
                return "unknown"
            if "no_site" in values:
                return "no_site"
            return "unreachable"

        by_probe = {
            p: Counter(existential(v, p) for v in grouped.values())
            for p in ("receipt", "choice", "decline")
        }
        within = Counter()
        for v in grouped.values():
            both = [
                r
                for r in v
                if all(
                    r.get(p, {}).get("answer") == "reach" for p in ("choice", "decline")
                )
            ]
            if both:
                within["both_same_source"] += 1
            elif any(x["answer"] == "unknown" for r in v for x in r.values()):
                within["unknown"] += 1
            else:
                within["not_both"] += 1
        reports[group] = {
            "inputs": len(grouped),
            "sources": len(pool),
            "by_source": assess.counts(pool.values()),
            "by_input": by_probe,
            "both_by_input": within,
            "max_sources_per_input": max(map(len, grouped.values())),
        }
    return reports


def main(a):
    d = a.root
    a.output.mkdir()
    stream = sorted((d / "stream").glob("*/plan.json"))
    prefix_names = [
        d / "early-named",
        d / "direct-named",
        d / "deeper-named",
        *[p.parent for p in stream],
    ]
    folded = [d / "large-proof", *sorted((d / "heavy").glob("*"))]
    batch_names = ["sat32", "bdd1", "bdd2", "bdd3", "explicit-last"]
    require(
        all((d / name / "settings.json").exists() for name in batch_names),
        "incomplete cohort",
    )
    for folder in [
        d / "pre-cohort",
        d / "ranks",
        d / "direct",
        d / "core-proof",
        d / "big-clean",
        d / "named",
        d / "bdd-named",
        *prefix_names,
        *folded,
    ]:
        require((folder / "records.json").is_file(), "incomplete batch " + str(folder))
    raw, refused = assess.collect(
        d / "cohort",
        False,
        [d / f for f in batch_names],
        [d / "pre-cohort", d / "ranks", d / "direct"],
        False,
        [d / "core-proof", d / "big-clean"],
        [
            d / ("strong-" + g)
            for g in ("live", "receipt", "previous", "blocked", "explicit")
        ],
    )
    require(not refused and len(raw) == 184, "observation count")
    write(a.output / "availability.json", raw)
    plan = read(d / "named/plan.json")
    require(plan == named.jobs(d / "layout"), "source set drift")
    member, errors = assess.collect(
        d / "named",
        True,
        [d / "named", d / "bdd-named"],
        prefix_names,
        False,
        folded,
        [d / "order", d / "absent"],
    )
    require(not errors and len(member) == len(plan) == 177, "named count")
    write(a.output / "members.json", member)
    summary = {"name_free": {}, "paired_modes": defaultdict(Counter)}
    summary["structure"] = raw_summary(d / "cohort", raw, summary["paired_modes"])
    for mode in ("free", "off"):
        summary["name_free"][mode] = assess.counts(
            [v for k, v in raw.items() if k.startswith(mode + "/")]
        )
    summary["named"] = group_by_input(plan, member)
    summary["solver"] = read(d / "sat32/settings.json")["solver"]
    summary["binary"] = digest(d / "current")
    require(
        summary["binary"] == read(d / "named/settings.json")["binary"],
        "binary mismatch",
    )
    write(a.output / "results.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    main(p.parse_args())
