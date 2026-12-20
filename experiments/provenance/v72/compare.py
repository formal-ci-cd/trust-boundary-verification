"""Match the same reference arms against the frozen binary. Keep input-level evidence local."""

import argparse, csv, re
from pathlib import Path
from collections import Counter
from audit import check, read, write, layer, scores, group, target, keys, digest


def best(row):
    return "composite" if row.get("composite", {}).get("status") == "flat" else "plain"


def main(dataset, work):
    graph = read(dataset / "resolved.json")
    pairs = []
    for name in ["old", "new"]:
        path = work / name / "results.json"
        report = read(work / (name + ".json"))
        records = read(path)
        check(
            digest(path) == report["trials"] and records["binary"] == report["binary"],
            "binary or records",
        )
        pairs.append(records)
    old, new = pairs
    check(
        old["solver"] == new["solver"] and old["binary"] != new["binary"],
        "solver / binaries",
    )
    check(graph.keys() == old["rows"].keys() == new["rows"].keys(), "keys")
    changes = Counter()
    sites = Counter()
    diag = Counter()
    lines = []
    for k, c in graph.items():
        arms = [p["rows"][k] for p in pairs]
        check(("composite" in arms[0]) == ("composite" in arms[1]), "catalog")
        edges = [e for e in c["edges"] if target(e)]
        first = next(
            (
                s
                for s in ("root", "workflow", "action")
                if any(layer(c, e) == s for e in edges)
            ),
            "other",
        )
        line = {"key": k, "layer": first}
        grades = []
        for release, r in zip(["old", "new"], arms, strict=True):
            arm = best(r)
            d = work / release / k / arm
            rec = r[arm]
            ok = rec["status"] == "flat"
            gs = scores(c, edges, d, ok)
            grades.append(gs)
            line[release + "_trial"] = r.get("composite", {}).get(
                "status", "unavailable"
            )
            line[release + "_grade"] = group(gs)
            if release == "new":
                line.update(
                    arm=arm,
                    status=rec["status"],
                    reason=rec.get("error", ""),
                    composite_reason=r.get("composite", {}).get("error", ""),
                    scenario=r.get("scenario", {}).get("error", ""),
                    sites=len(edges),
                    all_sites=gs.count("all"),
                    objects=rec.get("objects", ""),
                    named=rec.get("named", ""),
                )
                if ok and any(
                    v != "all" and layer(c, e) != "action"
                    for e, v in zip(edges, gs, strict=True)
                ):
                    m = read(d / "model.smv.map.json")
                    for e, v in zip(edges, gs, strict=True):
                        kind = layer(c, e)
                        if v == "all" or kind == "action":
                            continue
                        actual = keys(c, e)
                        codes = {
                            r["code"]
                            for r in m["ir"]["diagnostics"]
                            if re.sub(
                                r"（caller [^）]*）(?=\.steps\[)",
                                "",
                                r["source"]
                                .removeprefix("./")
                                .removeprefix(str(d) + "/"),
                            )
                            in actual
                        }
                        token = next(
                            (
                                name
                                for name in [
                                    "workspace-path",
                                    "action-contract",
                                    "artifact-name-expression-unresolved",
                                    "artifact-format",
                                ]
                                if name in codes
                            ),
                            "other",
                        )
                        diag[kind + "/" + v + "/" + token] += 1
        changes[line["old_grade"] + "->" + line["new_grade"]] += 1
        if "composite" in arms[0]:
            check(
                read(work / "old" / k / "composite/extra.json")
                == read(work / "new" / k / "composite/extra.json"),
                "catalog bytes",
            )
            changes["trial/" + line["old_trial"] + "->" + line["new_trial"]] += 1
        for e, b, a in zip(edges, *grades, strict=True):
            if a != b:
                sites[
                    layer(c, e)
                    + "/"
                    + e["ref"].split("@")[0].lower()[8:]
                    + "/"
                    + b
                    + "->"
                    + a
                ] += 1
        lines.append(line)
    out = work / "inputs.csv"
    if not out.exists():
        with out.open("x") as f:
            w = csv.DictWriter(f, fieldnames=list(lines[0]))
            w.writeheader()
            w.writerows(lines)
    with out.open() as f:
        check(
            list(csv.DictReader(f))
            == [{k: str(v) for k, v in line.items()} for line in lines],
            "input table",
        )
    summary = dict(
        transitions=changes,
        positions=sites,
        diagnostic_priority=diag,
        table=digest(out),
    )
    p = work / "comparison.json"
    if not p.exists():
        write(p, summary)
    check(summary == read(p), "recount")
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dataset", type=Path)
    p.add_argument("work", type=Path)
    a = p.parse_args()
    main(a.dataset, a.work.resolve())
