"""Pair by subject, not by file; count upload sites once for each unique input."""

from pathlib import Path
from collections import Counter
import sys
from rerun131 import V, emit, digest, require, read, BUILD

PINS = {
    "present": "feeb862ee64c7988b883d15da366a3d100405a6cd332207dbf6349965b11c389",
    "absent": "181f79ab498b685878c24f902dc881ccaaf3ac7b3d51576728662035d110d3fe",
    "literal": "bf18a4b6853bf4fb5ce3abf65f4a78900f04cc4ff80fec681ab266926d95c1fa",
    "no_literal": "afed080fc734c9c9ab3f38e171613459bf2ec358c1532f0d78fdf06995db59f1",
}
LEVELS = ["origin", "saved", "placed", "write"]


def profile(x):
    if x.get("status") not in ("match", "difference"):
        return "unknown"
    require(x["full"] == x["fast"]["answer"] and len(x["full"]) == 4, "full")
    return "".join({"reach": "1", "unreachable": "0"}[t] for t in x["full"])


def main(base, binary=BUILD):
    s = base / "stage131"
    prior = read(V / "v119/summary.json")
    tables = {}
    for mode, pin in PINS.items():
        source = s / (mode + ".json")
        rows = s / mode / "rows.json"
        concrete = base / "stage119" / (mode + ".json")
        require(
            digest(source) == pin and digest(concrete) == prior[mode]["local"], "inputs"
        )
        plan = read(source)
        observed = read(rows)
        local = read(concrete)
        require(observed.keys() == plan.keys(), "cohort")
        values = Counter()
        by_group = {}
        pairs = Counter()
        sites = {}
        deviations = {}
        visited = set()
        for k, x in plan.items():
            if x["setting"] == "off":
                continue
            i = x["key"]
            require(i not in visited, "duplicate")
            visited.add(i)
            sample = observed[k]
            p = profile(sample)
            raw = local[i]["stages"]
            values["observations"] += 1
            values["model_" + sample["status"]] += 1
            values["local_match"] += sample.get("full") == raw
            if p == "unknown" or sample["full"] != raw:
                deviations[k] = dict(reason=sample["status"], actual=p, local=raw)
            q = (
                x["section"]
                + ":"
                + x["setting"]
                + (":opaque" if x["opaque"] else ":explicit")
            )
            by_group.setdefault(q, Counter())[p] += 1
            for n, name in enumerate(LEVELS):
                values["local_" + name] += raw[n] == "reach"
                values[name] += p != "unknown" and p[n] == "1"
                values["model_only_" + name] += (
                    p != "unknown" and p[n] == "1" and raw[n] != "reach"
                )
            if x["setting"] != "input":
                continue
            mate = i + "-off"
            require(
                x["files"] == plan[mate]["files"]
                and plan[mate]["opts"] + ["--assume-upload-input"] == x["opts"],
                "pair",
            )
            alt = observed[mate]
            old = profile(alt)
            pairs[old + " to " + p] += 1
            if "unknown" in [old, p]:
                continue
            require(alt["sites"].keys() == sample["sites"].keys(), "sites")
            for site, t in sample["sites"].items():
                u = alt["sites"][site]
                key = tuple(sorted(x["files"].items())) + (site,)
                outcome = (
                    u["attempted"],
                    t["attempted"],
                    u["available"],
                    t["available"],
                    u["empty"],
                    t["empty"],
                    t["input_empty"],
                    t["unresolved"],
                )
                require(
                    sites.setdefault(key, outcome) == outcome,
                    "same inputs across observers",
                )
        require(visited == local.keys(), "cases")
        status = Counter()
        for off, on, av0, av1, empty0, empty1, miss, unresolved in sites.values():
            status.update(
                dict(
                    sites=1,
                    off_attempted=off,
                    on_attempted=on,
                    lost=off and not on,
                    gained=on and not off,
                    off_available=av0,
                    on_available=av1,
                    off_empty=empty0,
                    on_empty=empty1,
                    input_absent_at_pc=miss,
                    unresolved=unresolved,
                )
            )
        tables[mode] = dict(
            binary=binary,
            plan=pin,
            rows=digest(rows),
            primary=values,
            subgroups=by_group,
            paired=pairs,
            unique_uploads=status,
            differences=deviations,
            executed=Counter(r["status"] for r in observed.values()),
        )
        print(
            mode,
            values["observations"],
            values["local_match"],
            values["placed"],
            pairs,
            status,
        )
    emit(s / "summary.json", tables)


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:])
