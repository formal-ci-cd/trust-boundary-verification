"""Recompute utility separately from claimed receipt and from the assumed policy."""

import sys
from collections import Counter
from pathlib import Path

from check254 import PIN, encode, plan, read, require, sha
from utility import frontier


def score(path):
    raw = read(path.read_bytes())
    rows = raw["rows"]
    ref = plan()
    require(sha(encode(ref)) == PIN and rows.keys() == ref.keys(), "registry")
    counts = {}
    for k, r in rows.items():
        origin, _, succeeded, gate = ref[k]["args"]
        v = r["values"]
        require(
            "unknown" not in r
            and all(v[t] is True for t in ("end", "stored", "report")),
            k,
        )
        require(
            all(
                v[t] is False
                for t in ("bad_sender", "lost", "wrong_origin", "no_report")
            ),
            k,
        )
        require(
            v["receive"] is v["review_end"] and v["no_review"] is (not v["review_end"]),
            k,
        )
        require(
            set(r["traces"]) == {t for t in ("receive", "report") if v[t]}
            and all(0 < s < e for s, e in r["traces"].values()),
            k,
        )
        required = origin != "external" and succeeded
        forbidden = origin == "external" and v["receive"]
        require(
            v["denied"] is forbidden
            and v["privileged"] is (forbidden and gate != "readonly"),
            k,
        )
        n = {
            t: v[t]
            for t in (
                "report",
                "receive",
                "denied",
                "privileged",
                "external_any",
                "saved",
            )
        }
        n.update(
            required=required,
            missed=required and not v["receive"],
            extra=not required and v["receive"],
        )
        require(n == r["answer"] == ref[k]["expected"], k)
        counts.setdefault(gate, Counter()).update(n)
    return counts


if __name__ == "__main__":
    base = score(Path(__file__).with_name("results.json"))
    for s in sys.argv[1:]:
        require(score(Path(s)) == base, s)
    for k, v in sorted(base.items()):
        print(k, dict(v))
    for disclose in (False, True):
        print(disclose, frontier(disclose))
