"""Cross-check the public report inventory against the unfilled structural ballot."""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v532"))
from review532 import compare, need, template

PIN = "d0530420e197904c79ffd1c60ead259b54703541c3dc8f27917bf8f415f7ff38"


def check():
    raw = (D.parents[1] / "public-cases/registry/cases.json").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN, "registry changed")
    cases = json.loads(raw)["cases"]
    text = (D / "README.md").read_text()
    cited = re.findall(r"^\|\[[^\]]+\]\((https://[^)]+)\)\|", text, re.MULTILINE)
    need(Counter(cited) == Counter(c["sources"][0] for c in cases), "citations")
    need(Counter(c["channel"] for c in cases) == {"Artifact": 5, "Cache": 4}, "media")
    need(
        Counter(c["evidence"] for c in cases) == {"incident": 3, "disclosure": 6},
        "reports",
    )

    paired = [c["files"] for c in cases if c["status"] == "paired"]
    need(len(paired) == 4, "before/after")
    changed = [
        sum(f["before"] != f["after"] for f in fs) for fs in paired if len(fs) == 2
    ]
    need(sorted(changed) == [1, 1, 2], "changed definitions")

    blank = template()
    rows = blank[1:]
    need(len(rows) == 18 and not any(any(r[9:]) for r in rows), "blank fields")
    for phase in ("前", "後"):
        artifact = [r for r in rows if r[1:3] == [phase, "Artifact"]]
        need(len(artifact) == 5 and sum(int(r[3]) > 0 for r in artifact) == 4, phase)
        matches = [tuple(r[5:7]) for r in artifact if r[3:5] == ["2", "対応"]]
        need(
            Counter(matches)
            == {
                ("含む", "両側あり"): 1,
                ("含まず", "両側あり"): 1,
                ("含む", "両側は揃わず"): 1,
            },
            phase,
        )
    # Empty-template control only. Never manufacture reviewer decisions from tool results.
    result = compare(blank, blank, blank)
    need(
        result["全事例"] == 9
        and result["構文候補"] == result["候補の前後組"]["保留"] == 1
        and result["採用可能"] == 0,
        "admission",
    )
    print(
        "9 reports / 5 Artifact / 4 revisions paired / 3 sender–receiver pairs in both revisions / 1 eligible / 0 scored"
    )


if __name__ == "__main__":
    check()
