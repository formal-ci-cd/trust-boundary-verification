"""Count per-model evidence. No negative result comes from a restricted schedule."""

import json
import sys
from collections import Counter
from pathlib import Path

from witnesses import check, lines, read, sha

# isort: split
from records import distribution


def collect(base, d, group, direct):
    w = d / "original" / group
    verified = read(w / "verified.json")
    batches = read(w / "index.json")
    check(
        len(batches) == len(verified) > 0
        and all(z.items() <= v.items() for z, v in zip(batches, verified, strict=True)),
        "replay inputs",
    )
    trial = d / "trial" / group
    second = read(d / "second" / group / "answers.json")
    raw = base / "bench" / group
    rows = lines(raw / "reports.jsonl")
    check(
        sha(raw / "reports.jsonl") == read(raw / "inputs.json")["rows"] and len(rows) == 500,
        "subjects",
    )
    stats = {}
    for kind in ("save", "object"):
        first = read(trial / kind / "answers.json")
        expected = {str(r["id"]) for r in rows if kind in r["solver"]}
        check(first.keys() == expected, "targets")
        more = [v for v in second if v["kind"] == kind]
        check(all(first[v["id"]]["status"] == "unconfirmed" for v in more), "retry")
        tries = [dict(x, id=i, rank=1) for i, x in first.items()] + more
        valid = [v for v in tries if v["status"] == "present"]
        jobs = [r for r in verified if r["kind"] == kind]
        check(
            Counter((v["raw"], v["id"], v["depth"], v["rank"]) for v in valid)
            == Counter((r["log"], r["id"], r["depth"], r["rank"]) for r in jobs),
            "omitted witness",
        )
        counts = Counter()
        restored = set()
        first_ok = set()
        for z in jobs:
            i = z["id"]
            check(
                z["model"] == rows[int(i)]["solver"][kind] == sha(raw / kind / (i + ".smv")),
                "wrong original",
            )
            if z["status"] != "replayed":
                continue
            restored.add(i)
            if first[i]["status"] == "present":
                first_ok.add(i)
            counts.update(
                prefix=1,
                transitions=z["depth"],
                state_values=(z["depth"] + 1) * z["state"],
                input_values=z["depth"] * z["input"],
            )
        record = {
            "n": len(expected),
            "first": Counter(x["status"] for x in first.values()),
            "additional": Counter(x["status"] for x in more),
            "replays": Counter(z["status"] for z in jobs),
            "measurements": counts,
            "from_first": len(first_ok),
            "added_models": len(restored - first_ok),
            "witnesses": len(restored),
            "open": len(expected - restored),
            "depth": distribution([z["depth"] for z in jobs if z["status"] == "replayed"]),
        }
        if direct:
            s = raw / kind
            initial = read(s / "records.json")
            measured = read(s / "summary.json")
            check(
                initial.keys() == expected
                and measured["pin"] == sha(s / "SHA256SUMS")
                and measured["archive"] == sha(s / "traces.tgz"),
                "source pin",
            )
            cross = Counter()
            total = Counter()
            for i, r in initial.items():
                answer = r["existence"]
                check(answer in {"present", "absent", "unknown"}, "direct")
                check(not (answer == "absent" and i in restored), "contradictory evidence")
                cross[answer + (" + replay" if i in restored else " only")] += 1
                total["present" if i in restored else answer] += 1
            check(sum(total.values()) == len(expected), "partition")
            record.update(direct=measured, cross=cross, merged=total)
        stats[kind] = record
    return stats


if __name__ == "__main__":
    action = sys.argv[1]
    check(action in ("restricted", "combined"), "mode")
    base, d, out = map(Path, sys.argv[2:])
    results = {g: collect(base, d, g, action == "combined") for g in ("dev", "confirm")}
    out.write_text(json.dumps(results, sort_keys=True, indent=2) + "\n")
    for g, group in results.items():
        for kind, x in group.items():
            print(g, kind, x["witnesses"], x["n"], x.get("merged"), x.get("cross"))
