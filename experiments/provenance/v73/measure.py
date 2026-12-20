"""Compare the same definition sites in each mode. Model paths are local to the container."""

from collections import Counter, defaultdict
from pathlib import Path
import argparse, sys, re

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import target, keys, scores, group, layer
from compare import best
from run import check, read, write, digest


def locations(d, m, code):
    return {
        re.sub(
            r"（caller [^）]*）(?=\.steps\[)",
            "",
            item["source"].removeprefix("./").removeprefix(str(d) + "/"),
        )
        for item in m["ir"]["diagnostics"]
        if item["code"] == code
    }


def main(dataset, previous, work):
    graph = read(dataset / "resolved.json")
    paths = {"before": previous, "static": work / "static", "query": work / "query"}
    reports = {n: read(p / "results.json") for n, p in paths.items()}
    previous_report = read(V / "v72/new.json")
    check(
        digest(previous / "results.json") == previous_report["trials"], "frozen trials"
    )
    check(
        digest(dataset / "resolved.json")
        == read(V / "v71/lock.json")["entries"]["resolved.json"],
        "graph",
    )
    check(
        reports["before"]["binary"] == previous_report["binary"]
        and reports["static"]["binary"] == reports["query"]["binary"],
        "versions",
    )
    check(
        len(graph) == 1000
        and all(
            r["rows"].keys() == graph.keys()
            and r["solver"] == previous_report["solver"]
            for r in reports.values()
        ),
        "locks",
    )
    totals = defaultdict(Counter)
    positions = defaultdict(Counter)
    changes = defaultdict(Counter)
    root_grades = defaultdict(Counter)
    table = []
    for k, c in graph.items():
        edges = [e for e in c["edges"] if target(e)]
        rows = {n: r["rows"][k] for n, r in reports.items()}
        grades = {}
        tags = {}
        for n, r in rows.items():
            use = best(r)
            d = paths[n] / k / use
            rec = r[use]
            ok = rec["status"] == "flat"
            totals[n][rec["status"]] += 1
            totals[n]["composite_flat"] += int(use == "composite")
            if ok:
                for field in ["objects", "media", "named"]:
                    totals[n][field] += int(bool(rec[field]))
                check(
                    digest(d / "model.smv.map.json") == rec["mapping"]
                    and digest(d / "model.smv") == rec["model"],
                    "model",
                )
            grades[n] = scores(c, edges, d, ok)
            root_grades[n][group(grades[n])] += 1
            if ok and edges:
                m = read(d / "model.smv.map.json")
                tags[n] = {
                    code: locations(d, m, code)
                    for code in [
                        "workspace-path",
                        "cache-directory-query",
                        "windows-drive-path",
                        "runner-absolute-path",
                    ]
                }
            else:
                tags[n] = {}
            if n != "before":
                old = rows["before"]
                same = old[best(old)]
                check(("composite" in old) == ("composite" in r), "catalog")
                if "composite" in old:
                    check(
                        read(previous / k / "composite/extra.json")
                        == read(paths[n] / k / "composite/extra.json"),
                        "definitions",
                    )
                if use != best(old):
                    changes[n]["arm_change"] += 1
                if ok and rec.get("model") != same.get("model"):
                    changes[n]["smv_change"] += 1
                if rec["status"] != same["status"]:
                    changes[n]["flat_change"] += 1
                for field in ["objects", "media", "named"]:
                    if bool(same.get(field)) != bool(rec.get(field)):
                        changes[n][
                            field + ("_gain" if rec.get(field) else "_loss")
                        ] += 1
        for i, e in enumerate(edges):
            kind = layer(c, e)
            loc = keys(c, e)
            hit = {
                n: [t for t, values in tags[n].items() if any(v in values for v in loc)]
                for n in paths
            }
            baseline = grades["before"][i]
            focus = (
                kind != "action"
                and baseline in ("missing", "partial")
                and "workspace-path" in hit["before"]
            )
            record = {n: g[i] for n, g in grades.items()}
            if focus:
                table.append(
                    dict(
                        key=k,
                        edge=c["edges"].index(e),
                        layer=kind,
                        action=e["ref"].split("@")[0].lower()[8:],
                        grade=record,
                        diagnostics=hit,
                    )
                )
            for n, v in record.items():
                positions[n + "/" + kind][v] += 1
                if focus:
                    positions[n + "/focus"][v] += 1
                if baseline != v:
                    changes[n][
                        ("focus/" if focus else "other/") + baseline + "->" + v
                    ] += 1
    check(len(table) == 95 and sum(x["layer"] == "root" for x in table) == 82, "cohort")
    check(
        root_grades["before"] == previous_report["first_and_all"]["combined/all"],
        "prior",
    )
    for n in paths:
        check(
            sum(root_grades[n].values()) == 1000
            and sum(positions[n + "/focus"].values()) == 95,
            "counts",
        )
    summary = dict(
        binary=reports["static"]["binary"],
        solver=reports["static"]["solver"],
        trials={n: digest(p / "results.json") for n, p in paths.items()},
        totals=totals,
        positions=positions,
        changes=changes,
        grades=root_grades,
        inputs=len({x["key"] for x in table}),
    )
    for name, obj in [("summary", summary), ("focus", table)]:
        p = work / (name + ".json")
        if not p.exists():
            write(p, obj)
        check(read(p) == obj, "summary")
    print(summary["inputs"], dict(totals), dict(changes), dict(root_grades))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ["dataset", "previous", "work"]:
        p.add_argument(k, type=Path)
    a = p.parse_args()
    main(a.dataset, a.previous.resolve(), a.work.resolve())
