"""Make a public, aggregate result from the private per-model audit trail."""

import json
import sys
from collections import Counter
from pathlib import Path

from cohort import COMMANDS, digest, load, require
from delta import finish as reconcile
from retry import finish


def main(root, dest):
    reconcile(root / "full", root / "final", root / "delta", root / "xeon")
    first = load(root / "xeon/final.json")
    for batch in ["save", "member"]:
        finish(root, batch)
    summary = {}
    for kind in COMMANDS:
        retry = "save" if kind == "save" else "member"
        extra = load(root / "extra" / retry / "outcomes.json")
        out = Counter()
        base = first[kind]
        depths = []
        detailed = Counter()
        for i, r in base.items():
            status = r["existence"]
            key = str(int(i) + 1000) if kind == "member" else i
            if key in extra:
                row = extra[key]
                require(row["model"] == r["model"] and status == "unknown", "retry drift")
                detailed[(row["status"] if row["code"] == 0 else "exit-" + str(row["code"]))] += 1
                if row["status"] == "present":
                    status = "present"
                    if kind != "save":
                        depths.append(row["depth"])
            out[status] += 1
        summary[kind] = {
            "count": len(base),
            "reused": sum(not r["rerun"] for r in base.values()),
            "direct_invariant": Counter(r["invariant"] for r in base.values()),
            "initial_exit": Counter(r["exit"] for r in base.values()),
            "initial": Counter(r["existence"] for r in base.values()),
            "extension": detailed,
            "extra_witness_depths": sorted(depths),
            "combined": out,
        }
        print(kind, summary[kind])
    proofs = load(root / "decomposition.json")
    require(
        proofs["model"] == first["object"]["238"]["model"]
        and proofs["save"] == first["save"]["238"]["model"],
        "composition",
    )
    rounded = {
        "profiles": summary,
        "sha256": {
            str(f.relative_to(root)): digest(f)
            for f in sorted(root.rglob("*.tgz"))
            if "xeon" in f.parts or "extra" in f.parts
        },
        "decomposition": proofs,
    }
    dest.write_text(json.dumps(rounded, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
