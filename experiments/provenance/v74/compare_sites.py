"""Offline comparison, no execution of workflows, no vendor names in public output."""

from collections import Counter, defaultdict
from pathlib import Path
import argparse, csv, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import target, scores, group, keys
from compare import best
from run import check, read, write, digest

sys.path.insert(0, str(V / "v73"))
from measure import locations


def inspect_model(model, d, loc):
    tags = {
        "producer-path-assumption",
        "external-path-assumption",
        "post-env-assumption",
        "isolated-action-root",
        "workspace-path",
        "action-input",
        "artifact-format",
        "cache-directory-query",
        "path-reserved-env",
        "path-matrix-empty",
        "path-quoted-pattern",
        "path-shell-token",
    }
    return ",".join(sorted(t for t in tags if locations(d, model, t).intersection(loc)))


def emit(path, obj):
    if not path.exists():
        write(path, obj)
    check(read(path) == obj, "recount " + path.name)


def measure(dataset, old, work):
    check(
        digest(dataset / "resolved.json")
        == read(V / "v71/lock.json")["entries"]["resolved.json"],
        "graph",
    )
    graph = read(dataset / "resolved.json")
    prior = read(V / "v73/summary.json")
    check(
        digest(old / "positions.csv") == read(V / "v73/classification.json")["table"],
        "cohort",
    )
    with (old / "positions.csv").open() as f:
        positions = {
            (r["key"], int(r["edge"])): r
            for r in csv.DictReader(f)
            if r["query"] != "all"
        }
    check(len(positions) == 68, "68")
    dirs = {
        "before": old / "query",
        **{q: work / q for q in ["static", "query", "producer", "external"]},
    }
    trials = {q: digest(d / "results.json") for q, d in dirs.items()}
    check(trials["before"] == prior["trials"]["query"], "prior")
    runs = {q: read(d / "results.json") for q, d in dirs.items()}
    check(len({runs[q]["binary"] for q in dirs if q != "before"}) == 1, "versions")
    check(
        len(graph) == 1000
        and all(
            r["solver"] == prior["solver"] and r["rows"].keys() == graph.keys()
            for r in runs.values()
        ),
        "keys",
    )
    counts = defaultdict(Counter)
    detail = defaultdict(Counter)
    grades = defaultdict(Counter)
    movement = defaultdict(Counter)
    gain = defaultdict(Counter)
    families = defaultdict(Counter)
    changed = defaultdict(set)
    evidence = defaultdict(Counter)
    remaining = Counter()
    entries = []
    roots = []
    for k, c in graph.items():
        root = dict(key=k)
        numbered = [(i, e) for i, e in enumerate(c["edges"]) if target(e)]
        edges = [e for _, e in numbered]
        records = {}
        results = {}
        notes = {}
        for mode, d in dirs.items():
            row = runs[mode]["rows"][k]
            which = best(row)
            selected = row[which]
            records[mode] = selected
            check(
                ("composite" in row) == ("composite" in runs["before"]["rows"][k]),
                "catalog",
            )
            if "composite" in row:
                check(
                    read(d / k / "composite/extra.json")
                    == read(old / "query" / k / "composite/extra.json"),
                    "catalog sources",
                )
                counts[mode]["composite/" + row["composite"]["status"]] += 1
            ok = selected["status"] == "flat"
            path = d / k / which
            flags = read(path / "trial.json")["flags"]
            check(
                ("--abstract-cache-dirs" in flags) == (mode != "static"),
                "directory option",
            )
            check(
                ("--path-model" in flags) == (mode in ("producer", "external")), "mode"
            )
            if "--path-model" in flags:
                check(flags[flags.index("--path-model") + 1] == mode, "path option")
            counts[mode][selected["status"]] += 1
            if ok:
                check(
                    digest(path / "model.smv") == selected["model"]
                    and digest(path / "model.smv.map.json") == selected["mapping"],
                    "raw",
                )
                for field in ["objects", "media", "named"]:
                    counts[mode][field] += int(bool(selected[field]))
            if ok and selected["named"]:
                model = read(path / "model.smv.map.json")
                named = model.get("member_receipts", [])
                check(len(named) == selected["named"], "receipts")
                if any(r["destination"].startswith("/run-sibling/") for r in named):
                    evidence[mode]["sibling_inputs"] += 1
                evidence[mode]["sibling_receipts"] += sum(
                    r["destination"].startswith("/run-sibling/") for r in named
                )
            results[mode] = scores(c, edges, path, ok)
            label = group(results[mode])
            grades[mode][label] += 1
            root[mode] = label
            if mode not in ["before", "static"]:
                original = records["before"]
                if selected["status"] != original["status"]:
                    movement[mode]["status"] += 1
                if selected.get("model") != original.get("model"):
                    movement[mode]["smv"] += 1
                for field in ["objects", "media", "named"]:
                    if bool(selected.get(field)) != bool(original.get(field)):
                        movement[mode][
                            field + ("_gain" if selected.get(field) else "_loss")
                        ] += 1
            if ok and any((k, i) in positions for i, e in numbered):
                m = read(path / "model.smv.map.json")
                for i, e in numbered:
                    if (k, i) in positions:
                        notes[mode, i] = inspect_model(m, path, keys(c, e))
        roots.append(root)
        for index, (i, e) in enumerate(numbered):
            focus = (k, i) in positions
            values = {q: results[q][index] for q in dirs}
            b = values["before"]
            for mode, value in values.items():
                if mode not in ["before", "static"] and b != value:
                    movement[mode][
                        ("focus/" if focus else "other/") + b + "->" + value
                    ] += 1
                if focus:
                    detail[mode][value] += 1
            if not focus:
                continue
            row = positions[k, i]
            check(b == row["query"], "position")
            first = next(
                (q for q in ["query", "producer", "external"] if values[q] == "all"),
                "remaining",
            )
            if first == "remaining":
                reasons = [
                    v
                    for v in notes.get(("external", i), "").split(",")
                    if v.startswith("path-")
                ]
                remaining["+".join(reasons) or "unclassified"] += 1
            if first in ("producer", "external"):
                check(
                    "path-assumption" in notes.get((first, i), ""),
                    "missing assumption label",
                )
            changed[first].add(k)
            gain[first][row["action"]] += 1
            families[row["category"]][first] += 1
            entries.append(
                dict(
                    key=k,
                    edge=i,
                    category=row["category"],
                    action=row["action"],
                    layer=row["layer"],
                    **values,
                    first=first,
                    **{q + "_diagnostics": notes.get((q, i), "") for q in dirs},
                )
            )
    check(
        len(entries) == 68 and grades["before"] == prior["grades"]["query"], "coverage"
    )
    for name, data in [("positions", entries), ("inputs", roots)]:
        file = work / (name + ".csv")
        if not file.exists():
            with file.open("x") as f:
                writer = csv.DictWriter(f, fieldnames=list(data[0]))
                writer.writeheader()
                writer.writerows(data)
        with file.open() as f:
            check(
                list(csv.DictReader(f))
                == [{k: str(v) for k, v in line.items()} for line in data],
                name,
            )
    summary = dict(
        binary=runs["query"]["binary"],
        solver=runs["before"]["solver"],
        trials=trials,
        coverage=grades,
        totals=counts,
        focus=detail,
        movement=movement,
        by_action=gain,
        sibling=evidence,
        remaining=remaining,
        by_category=families,
        distinct={q: len(s) for q, s in changed.items()},
        cohort=len({k for k, i in positions}),
        table=digest(work / "positions.csv"),
        inputs=digest(work / "inputs.csv"),
    )
    emit(work / "summary.json", summary)
    print(dict(grades), dict(detail), dict(movement))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["dataset", "old", "work"]:
        p.add_argument(name, type=Path)
    a = p.parse_args()
    measure(a.dataset, a.old.resolve(), a.work.resolve())
