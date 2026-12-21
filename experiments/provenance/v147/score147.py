from normal147 import (
    read,
    digest,
    emit,
    require,
    Counter,
    defaultdict,
    LEVELS,
    sys,
    Path,
)


def summary(s):
    ref = s / "plan.json"
    raw = s / "full/rows.json"
    require(
        digest(ref)
        == "2fbe9b1279f288d6e97b2dd62c75ea7f913be724ad76a4fba392c315d9f2817e",
        "inputs",
    )
    fixed = read(ref)
    answers = read(raw)
    require(fixed.keys() == answers.keys(), "cohort")
    results = {}
    for side in ("before", "files"):
        records = defaultdict(list)
        definitions = [set(), set()]
        for k, t in fixed.items():
            x = t[side]
            row = answers[k]
            for i, n in enumerate(["source.yml", "reader.yml"]):
                definitions[i].add(x[n])
            f = tuple(x[n] for n in ["source.yml", "reader.yml", "settings.json"])
            require(
                row["status"] in ("same_model", "match", "difference"), "incomplete"
            )
            expected = t["expected"] if side == "before" else row["result"]
            records[(*f, tuple(t["opts"]))].append(expected)
        require(all(all(u == a[0] for u in a) for a in records.values()), "determinism")
        data = dict(source=len(definitions[0]), reader=len(definitions[1]))
        for depth, group in [(2, "pairs"), (3, "scenarios"), (4, "subjects")]:
            unique = defaultdict(list)
            for t, seq in records.items():
                unique[t[:depth]].append(seq[0])
            hits = {
                q: sum(
                    any(row[i] == "reach" for row in rows) for rows in unique.values()
                )
                for i, q in enumerate(LEVELS)
            }
            data[group] = dict(n=len(unique), **hits)
        results[side] = data
    same = Counter(row["status"] for row in answers.values())
    report = dict(
        counts=results,
        model_comparison=same,
        rows=digest(raw),
        plan=digest(ref),
        changed_maps=sum(not r["unchanged_map"] for r in answers.values()),
        smv=len(set(r["model"] for r in answers.values())),
        models_with_mapping=len(
            set((r["model"], r["mapping"]) for r in answers.values())
        ),
    )
    emit(s / "summary.json", report)
    print(results, same)


if __name__ == "__main__":
    summary(Path(sys.argv[1]))
