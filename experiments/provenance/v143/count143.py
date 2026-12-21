"""Explicit denominators for model-checked subjects, byte-identical workflow pairs and scenarios."""

from pathlib import Path
from collections import defaultdict, Counter
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v131"))
from score131 import PINS, read, require, emit, digest, profile, LEVELS


def counts(entries):
    src = {x[0] for x in entries}
    dst = {x[1] for x in entries}
    out = dict(
        source=len(src),
        receiver=len(dst),
        definitions=len(src | dst),
        settings=len(set(x[2] for x in entries)),
        raw_rows=len(entries),
        raw_reached={
            n: sum(t[4][i] == "1" for t in entries) for i, n in enumerate(LEVELS)
        },
        unique_smv=len(set(t[6] for t in entries)),
        unique_smv_and_map=len(set(t[6:8] for t in entries)),
        original_settings=len(set(t[:4] + (t[8],) for t in entries)),
    )
    for name, n in [("pair", 2), ("scenario", 3), ("observation", 4)]:
        bins = defaultdict(list)
        for row in entries:
            bins[row[:n]].append(row)
        group = dict(n=len(bins), sizes=Counter(str(len(x)) for x in bins.values()))
        if n == 4:
            require(
                all(len({x[4:8] for x in members}) == 1 for members in bins.values()),
                "matching repeated runs",
            )
        for i, stage in enumerate(LEVELS):
            report = Counter()
            for rows in bins.values():
                hits = [t for t in rows if t[4][i] == "1"]
                report["some"] += bool(hits)
                report["all"] += len(hits) == len(rows)
                report["mixed"] += 0 < len(hits) < len(rows)
                report["only_opaque"] += bool(hits) and all(t[5] for t in hits)
            group[stage] = report
        out[name] = group
    # Keep the same observer (flags, target and step); vary only the execution settings.
    settings = defaultdict(dict)
    for a, b, c, opt, r, *_ in entries:
        alternatives = settings[(a, b, opt)]
        require(alternatives.setdefault(c, r) == r, "same input with different answer")
    out["observer_fixed"] = dict(
        n=len(settings),
        multiple=sum(len(v) > 1 for v in settings.values()),
        flips={
            n: sum(len({s[i] for s in v.values()}) > 1 for v in settings.values())
            for i, n in enumerate(LEVELS)
        },
    )
    return out


def main(base, dest):
    records = base / "present/rows.json"
    p = base / "present.json"
    pin = read(V / "v131/summary.json")["present"]
    require(digest(records) == pin["rows"] and digest(p) == PINS["present"], "archive")
    answers = read(records)
    plan = read(p)
    require(plan.keys() == answers.keys(), "membership")
    data = defaultdict(list)
    for k, r in plan.items():
        if r["setting"] == "off":
            continue
        s = profile(answers[k])
        require(s != "unknown", "primary")
        for n, h in r["files"].items():
            require(digest(base / "present" / k / n) == h, "input hash")
        t = tuple(
            r["files"][n] for n in ("source.yml", "reader.yml", "settings.json")
        ) + (
            tuple(r["opts"]),
            s,
            r["opaque"],
            answers[k]["model"],
            answers[k]["mapping"],
            r["prior"],
        )
        for group in ("all", r["section"], r["setting"]):
            data[group].append(t)
    out = {k: counts(rows) for k, rows in data.items()}
    require(len(data["all"]) == 7200, "total")
    require(
        all(out["all"]["raw_reached"][s] == pin["primary"][s] for s in LEVELS),
        "stages",
    )
    emit(dest / "summary.json", out)
    print(out["all"])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
