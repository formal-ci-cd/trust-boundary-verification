"""Publish only transfer counts and controls, never source files or repository verdicts."""

import json
import sys
from collections import Counter
from pathlib import Path

from search import TARGET, check, read, sha


def summarize(root):
    rows = read(root / "answers.json")
    check(
        len(rows) == 98 and len({(r["group"], r["id"], r["mode"], r["rank"]) for r in rows}) == 98,
        "coverage",
    )
    report = {"subjects": len(TARGET), "attempts": len(rows), "results": {}}
    for mode in ("success", "free", "direct"):
        hits = [r for r in rows if r["mode"] == mode]
        report["results"][mode] = {
            "count": Counter(r["status"] for r in hits),
            "models": len({(r["group"], r["id"]) for r in hits if r["status"] == "replayed"}),
        }
    proofs = read(root / "proofs2/results.json")
    for g, idx in TARGET:
        answers = [r for r in rows if r["group"] == g and r["id"] == idx]
        reached = {r["mode"] for r in answers if r["status"] == "replayed"}
        if reached:
            check(reached == {"success", "free", "direct"}, "distinction")
        else:
            check(
                {r["original"] for r in answers} == {proofs[g]["base"]}
                and proofs[g]["result"] == "true",
                "proof",
            )
    changed = read(root / "delta.json")
    check(len(changed) == 4 and len({r["base"] for r in changed}) == 1, "delta")
    report.update(
        proofs=proofs,
        delta={
            "status": Counter(r["status"] for r in changed),
            "depths": [r.get("depth") for r in changed],
        },
    )
    report["batch"] = {
        folder: {
            "input": sha(root / folder / "SHA256SUMS"),
            "archive": sha(root / folder / "traces.tgz"),
        }
        for folder in ["search", "replay", "delta", "delta-replay"]
    }
    (root / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report["results"], report["delta"])


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
