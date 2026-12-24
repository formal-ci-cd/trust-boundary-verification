"""Compare the orbit-weighted solver observations row by row to two graph calculations."""

import gzip
import json
import subprocess
import sys
from collections import Counter
from hashlib import sha256

from check364 import DIR, check, get_panel, read
from orders364 import need, orbit, tag


def expanded():
    archive = read(gzip.decompress((DIR / "results.json.gz").read_bytes()))
    summary = read((DIR / "expected.json").read_bytes())
    _, reg = get_panel()
    check(archive, reg)
    rows = {}
    counts = Counter()
    classes = Counter()
    for key, (bits, *_) in archive["rows"].items():
        obs = dict(zip(sorted(reg[key]["expected"]), map(int, bits), strict=True))
        restored = obs["no_pr_artifact_boundary"]
        mask = sum(
            bit
            for bit, name in ((1, "only_yes"), (2, "only_no"), (4, "branch"))
            if obs["no_boundary_outcome_saved_entry_" + name]
        )
        need(
            mask and bool(mask & 5) == bool(restored) and obs["no_pr_object_restored"],
            key,
        )
        counts[mask] += 1
        pair = tuple(int(v, 16) for v in key.split("-"))
        related = orbit(*pair)
        need(len(related) == reg[key]["size"] and min(related) == pair, "weight")
        for elem in related:
            need(elem not in rows and tag(*min(orbit(*elem))) == key, "overlap")
            rows[elem] = mask
            classes[mask] += 1
    all_lines = b"".join(f"{c} {t} {rows[c, t]}\n".encode() for c, t in sorted(rows))
    need(sha256(all_lines).hexdigest() == summary["expanded"], "prefixes")
    for field, totals in (("types", classes), ("representative_types", counts)):
        need(json.loads(json.dumps(totals)) == summary[field], "totals")
        print(
            field,
            "positive",
            sum(n for k, n in totals.items() if k & 5),
            "branch",
            sum(n for k, n in totals.items() if k & 4),
        )
    for name in ["cut365", "obligations365"]:
        other = subprocess.check_output(
            [sys.executable, "-B", DIR.parent / "v365" / (name + ".py"), "--rows"]
        )
        need(other == all_lines, name)
        print(name, len(rows), "matches", len(other), "bytes")


if __name__ == "__main__":
    expanded()
