"""Compare the changed response handler with the archived pre-fix controls."""

import json
import sys
from pathlib import Path

D = Path(__file__).parent


def check(path):
    before = json.loads((D.parent / "v432/retest.json").read_bytes())
    after = json.loads(path.read_bytes())
    if (
        before["tools"][1] != after["tools"][1]
        or before["tools"][0] == after["tools"][0]
    ):
        raise ValueError("versions")
    old, new = before["rows"], after["rows"]
    ok = {"standard-control", "tables-control", "ag-control", "ag-early"}
    if old.keys() != new.keys() or {n for n, v in new.items() if v["exit"] == 0} != ok:
        raise ValueError("admission")
    for n, r in new.items():
        if n in ok:
            if (
                r != old[n]
                or not r["paths"]
                or not all(w["transition_ok"] and w["target"] for w in r["paths"])
            ):
                raise ValueError((n, r))
        elif r["paths"] or (r["status"] or "").startswith("completed-"):
            raise ValueError((n, r))
    for k, status in {
        "ag-sat_hang": "timeout",
        "standard-no_exit": "timeout",
        "ag-deadlock": "non-total-model",
        "ag-empty": "empty-initial-domain",
    }.items():
        if new[k]["status"] != status:
            raise ValueError(k)
    print(
        len(ok),
        "accepted",
        len(new) - len(ok),
        "non-completed",
        sum(v["exit"] == 0 for v in old.values()) - len(ok),
        "changed",
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else D / "after1.json")
