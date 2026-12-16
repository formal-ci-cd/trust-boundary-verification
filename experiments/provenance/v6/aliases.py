"""Post-hoc sensitivity to direct references in steps, with unchanged compiler input."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohorts import SETS, annotate, check, convert, read, score, sha

# isort: split
from cohort import lines


def analyze(binary, root, dest):
    dest.mkdir()
    reports = {}
    for tag, (index, files, pin) in SETS.items():
        if tag == "confirm":
            index, files = root / index, root / files
        out = dest / (tag + ".jsonl")
        with out.open("x") as handle:
            subprocess.run(
                ["ruby", Path(__file__).with_name("sites.rb"), index, files, pin, "step-aliases"],
                check=True,
                stdout=handle,
            )
        orig = root / "bench" / tag
        rows = lines(orig / "reports.jsonl")
        old = lines(orig / "sites.jsonl")
        check(
            len(rows) == 500 and read(orig / "inputs.json")["compiler"] == sha(binary), "identity"
        )
        alias = Counter()
        via = Counter()
        for r, a, b in zip(rows, old, lines(out), strict=True):
            check(r["input"] == a["sha"] == b["sha"] and a["id"] == b["id"] == r["id"], "order")
            check(
                a["sites"] == [s for s in b["sites"] if "step-alias" not in s["flags"]],
                "direct drift",
            )
            for flag in ["references", "step-references", "unresolved-step"]:
                alias[flag] += b["counts"].get(flag, 0)
            if a["sites"] == b["sites"]:
                continue
            with tempfile.TemporaryDirectory() as td:
                w = Path(td)
                shutil.copyfile(Path(files) / (a["sha"] + ".yml"), w / "input.yml")
                check(sha(w / "input.yml") == a["sha"], "input")
                scan, m = convert(binary, w, ["./input.yml"])
                check(
                    scan["status"] == r["scan"]["status"]
                    and scan.get("sha") == r["scan"].get("sha"),
                    "compiler drift",
                )
                ann = annotate(b["sites"], m, "input.yml")
                check(
                    [x for x in ann if "step-alias" not in x["flags"]] == r["scan"]["sites"],
                    "label drift",
                )
                r["scan"]["sites"] = ann
                via.update((x["action"], x["status"]) for x in ann if "step-alias" in x["flags"])
        rep = score(rows, "scan")
        reports[tag] = {
            "count": alias,
            "sites": {x + " / " + y: n for (x, y), n in via.items()},
            "save": rep["save"]["status"],
            "restore": rep["restore"]["status"],
        }
        print(tag, reports[tag])
    (dest / "result.json").write_text(json.dumps(reports, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    analyze(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
