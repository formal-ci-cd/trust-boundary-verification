"""Rebase the public aggregates to the immediate predecessor; don't change the archive."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from cohort import COMMANDS, lines, load, require
from summary import main as summarize


def compare(prev, current, combined):
    a, b = [lines(p / "rows.jsonl") for p in [prev, current]]
    require(
        len(a) == len(b) == 500
        and load(prev / "pins.json")["sites"] == load(current / "pins.json")["sites"],
        "cohort",
    )
    combined.mkdir()
    with (combined / "rows.jsonl").open("x") as f:
        for i, (old, new) in enumerate(zip(a, b, strict=True)):
            require(
                old["id"] == new["id"] == i
                and old["sha"] == new["sha"]
                and old["counts"] == new["counts"],
                "case",
            )
            require(
                old["before"].get("sha") == new["before"].get("sha")
                and old["before"].get("status") == new["before"].get("status"),
                "baseline",
            )
            merged = dict(new, before=old["after"])
            print(json.dumps(merged), file=f)
    for k in COMMANDS:
        (combined / k).mkdir()
        (combined / k / "SHA256SUMS").write_bytes((current / k / "SHA256SUMS").read_bytes())
    (combined / "measured.jsonl").write_bytes((current / "measured.jsonl").read_bytes())
    summarize(combined, combined / "summary.json", combined / "steps.html")
    report = load(combined / "summary.json")
    for k in ["save_changes", "restore_changes", "solver", "changed_smv", "projection"]:
        print(k, report[k])
    for k in ["save", "restore"]:
        print(k, report["after"][k]["status"], report["after"][k]["missing"])
    print("with objects", report["after"]["with_object"], "counts", report["after"]["objects"])


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
