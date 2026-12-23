"""Separate time changes from route changes; cross-check individual questions."""

import sys
from collections import Counter
from pathlib import Path

from compare282 import dump, need, read


def diff(root):
    a, b = [
        read((root / tag / "audited.json").read_bytes()) for tag in ("before", "after")
    ]
    need(len(a) == 1000 and a.keys() == b.keys(), "panels")
    changes = []
    for k in sorted(a):
        x, y = a[k], b[k]
        need(
            x["answers"] == y["answers"] and x["traces"].keys() == y["traces"].keys(), k
        )
        for t in sorted(x["traces"]):
            u, v = x["traces"][t], y["traces"][t]
            if u == v:
                continue
            [left], [right] = u, v
            kind = "position"
            if left[:2] != right[:2]:
                need(t in ("p2", "write"), "named route change")
                for route in [left[0], right[0]]:
                    need(
                        all(record["answers"][route] is True for record in (x, y)),
                        route,
                    )
                same_sender = left[1] == right[1]
                same_receiver = left[0].rsplit("_", 1)[0] == right[0].rsplit("_", 1)[0]
                kind = (
                    "receiver" if same_sender else "sender" if same_receiver else "both"
                )
            changes.append([k, t, kind, left, right])
    return changes


if __name__ == "__main__":
    root = Path(sys.argv[1])
    raw = diff(root)
    out = root / "traces.json"
    if "--audit" not in sys.argv:
        dump(out, raw)
    need(raw == read(out.read_bytes()), "summary")
    print(
        Counter(row[2] for row in raw),
        len({r[0] for r in raw}),
        len({r[0] for r in raw if r[2] != "position"}),
    )
