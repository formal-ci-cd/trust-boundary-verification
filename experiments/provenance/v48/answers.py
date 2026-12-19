"""Check the multiset of all CTL answers per input against the cross-host result."""

import hashlib
import json
import sys
from pathlib import Path

PIN = "1bf75daa0ce48cdc03af7deff50944112d067845dbde5661871c799227694aa9"


def verify(root):
    rows = {}
    for i in range(128):
        k = f"{i:07b}"
        d = json.loads((root / k / "dynamic/answer.json").read_bytes())
        if d["initial_states_nonempty"] is not True or not d["status"].startswith(
            "completed-"
        ):
            raise ValueError("incomplete " + k)
        rows[k] = sorted((r["expression"], r["value"]) for r in d["properties"])
        if not all(type(v) is bool for _, v in rows[k]):
            raise ValueError("non-boolean " + k)
    body = json.dumps(rows, separators=(",", ":"), sort_keys=True).encode()
    if sum(map(len, rows.values())) != 5120 or hashlib.sha256(body).hexdigest() != PIN:
        raise ValueError("unexpected CTL responses")
    print("5120 answers", PIN)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
