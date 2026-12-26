"""Validate the saved CLI experiment against the registered mock suite."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from controls446 import matrix

D = Path(__file__).resolve().parent


def verify(path):
    data = json.loads(path.read_text())
    assert len(bytes.fromhex(data["cli"])) == 32
    assert data["script"] == hashlib.sha256((D / "controls446.py").read_bytes()).hexdigest()
    rows = data["rows"]
    cases = list(matrix())
    assert len(rows) == len(cases) == 65 and set(rows) == {f"{m}-{k}" for m, k, _ in cases}
    counts = Counter()
    for mode, kind, _ in cases:
        name = f"{mode}-{kind}"
        r = rows[name]
        assert r["mismatch"] == [] and r["called"] == (mode != "preflight"), (name, r)
        if mode == "preflight":
            expected = None
        elif kind in ("mixed", "select_false", "select_true", "ordinary"):
            expected = "completed-within-finite-model"
        else:
            expected = {"empty": "empty-initial-domain", "deadlock": "non-total-model",
                        "empty_ctl": "empty-ctl-initial-domain", "timeout": "timeout"}.get(kind, "verification-failed")
        assert r["status"] == expected and (r["exit"] == 0) == (expected == "completed-within-finite-model"), name
        counts[expected or "before_solver"] += 1
    print(dict(counts))


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else D / "results.json")
