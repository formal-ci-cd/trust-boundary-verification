"""There is one question per concrete source, abstract source and recipient combination."""

from pathlib import Path
from collections import Counter, defaultdict
import sys
from sibling import read, digest, emit, require, design


def main(d):
    pin = "4fa151a65ced4c4685a8e99a1e470062924a52f425ff017933acb6007d8199d6"
    require(digest(d / "plan.json") == pin, "plan")
    items = dict(design())
    rows = read(d / "grid/rows.json")
    require(items.keys() == rows.keys(), "cases")
    groups = defaultdict(Counter)
    aliases = defaultdict(dict)
    indexed = {}
    for k, r in rows.items():
        v = items[k]
        a = r["answers"]
        x = v["x"]
        require(
            r["status"] == "tested"
            and not r["diff"]
            and a
            == r["methods"]["sat"]["answer"]
            == r["methods"]["backward"]["answer"],
            "solver",
        )
        require(
            a
            == {
                term: "reach" if y else "unreachable"
                for term, y in v["expected"].items()
            },
            "reference",
        )
        group = k.split("-")[0]
        aliases[group][v["mode"]] = a
        for label in (v["mode"], v["mode"] + "/" + x["medium"] + "/" + x["origin"]):
            entry = groups[label]
            entry["trials"] += 1
            entry.update(t for t, status in a.items() if status == "reach")
            entry["both_possible"] += a["sibling_only"] == a["target"] == "reach"
        indexed[tuple(sorted(dict(x, mode=v["mode"]).items()))] = a
    differences = Counter()
    for pair, a in indexed.items():
        for field in ["tail", "assume"]:
            x = dict(pair)
            if not x[field]:
                continue
            x[field] = False
            differences[field + "_comparisons"] += 1
            differences[field + "_differences"] += (
                a != indexed[tuple(sorted(x.items()))]
            )
    for k, states in aliases.items():
        require(set(states) == {"absent", "present", "opaque"}, "triples")
        for term, value in states["opaque"].items():
            differences["comparisons"] += 1
            differences["union_differences"] += (value == "reach") != any(
                states[z][term] == "reach" for z in ("present", "absent")
            )
    emit(
        d / "summary.json",
        dict(
            plan=pin,
            table=digest(d / "grid/rows.json"),
            triples=len(aliases),
            differences=differences,
            groups=groups,
        ),
    )
    print(differences)
    for key in ("present", "absent", "opaque"):
        print(key, groups[key])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
