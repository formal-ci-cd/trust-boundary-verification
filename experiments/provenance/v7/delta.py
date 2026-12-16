"""Pair the same input rows; package only changed model bytes and count losses separately."""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from cohorts import REQUEST, check, pack, read, score, sha

# isort: split
from cohort import lines


def compare(old, new, target):
    target.mkdir()
    result = {}
    for group in ["dev", "confirm"]:
        d = target / group
        d.mkdir()
        data = []
        for base in [old, new]:
            path = base / "bench" / group
            rows = lines(path / "reports.jsonl")
            identity = read(path / "inputs.json")
            check(
                identity["sites"] == sha(path / "sites.jsonl")
                and identity["rows"] == sha(path / "reports.jsonl"),
                "manifest",
            )
            check(len(rows) == 500, "cohort")
            stats = score(rows, "scan")
            check(all(v == read(path / "summary.json")[k] for k, v in stats.items()), "summary")
            data.append(rows)
        check(
            sha(old / "bench" / group / "sites.jsonl")
            == sha(new / "bench" / group / "sites.jsonl"),
            "changed sample",
        )
        before, after = data
        sources = Counter()
        arrows = {k: Counter() for k in ["save", "restore", "category", "status"]}
        tasks = {k: [] for k in REQUEST}
        for i, (a, b) in enumerate(zip(before, after, strict=True)):
            check(a["id"] == b["id"] == i and a["input"] == b["input"], "index")
            for kind in REQUEST:
                x = a["solver"].get(kind)
                y = b["solver"].get(kind)
                if x == y:
                    continue
                sources[kind + ("-new" if not x else "-lost" if not y else "-changed")] += 1
                if y:
                    tasks[kind].append(i)
            arrows["status"][a["scan"]["status"] + " -> " + b["scan"]["status"]] += 1
            arrows["category"][
                a.get("graph", {}).get("category", "-")
                + " -> "
                + b.get("graph", {}).get("category", "-")
            ] += 1
            for sa, sb in zip(a["scan"]["sites"], b["scan"]["sites"], strict=True):
                check(sa["src"] == sb["src"] and sa["action"] == sb["action"], "site")
                for k, actions, col in [
                    ("save", ["upload-artifact", "cache", "cache/save"], "status"),
                    ("restore", ["download-artifact", "cache", "cache/restore"], "lookup"),
                ]:
                    if sa["action"] in actions:
                        arrows[k][sa.get(col, "rejected") + " -> " + sb.get(col, "rejected")] += 1
        for kind, ids in tasks.items():
            if not ids:
                continue
            wd = d / kind
            wd.mkdir()
            (wd / "commands").write_bytes(REQUEST[kind])
            (wd / "order").write_text("".join(f"{i}\n" for i in ids))
            for i in ids:
                f = wd / f"{i}.smv"
                shutil.copyfile(new / "bench" / group / kind / f.name, f)
                check(after[i]["solver"][kind] == sha(f), "identity")
            pack(wd, [wd / "commands", wd / "order", *[wd / f"{i}.smv" for i in ids]])
        print(group, sources, arrows["save"], arrows["restore"])
        result[group] = {"changed": sources, "transitions": arrows}
    (target / "report.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
