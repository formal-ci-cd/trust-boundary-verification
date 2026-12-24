"""Keep the versioned input identity; partial answers remain outside the denominator."""

import json
import sys
from collections import Counter
from pathlib import Path

from check294 import need, read, records, sha

P = Path(__file__).parent


def pack(paths):
    files = [p.read_bytes() for p in paths]
    x, y = map(read, files)
    need(x["tools"] == y["tools"], "executables")
    header = {"tools": x["tools"], "raw": [sha(v) for v in files]}
    lines = [json.dumps(header, sort_keys=True)]
    for d in (x, y):
        for k, r in sorted(d["rows"].items()):
            need(r["matches"], k)
            lines.append(
                json.dumps(
                    [
                        k,
                        r["group"],
                        r["status"],
                        "".join(str(int(b)) for b in r.get("values", [])),
                        r.get("diagnostics", []),
                    ],
                    separators=(",", ":"),
                )
            )
    return ("\n".join(lines) + "\n").encode()


def summarize(data):
    _, *lines = data.splitlines()
    totals = {}
    seen = set()
    cases = records()
    for line in lines:
        k, g, status, bits, diag = read(line)
        need(k not in seen and (g == "controls") == (k in cases), k)
        seen.add(k)
        if k in cases:
            r = cases[k]
            need(
                r["status"] == status
                and (
                    r["expected"] is None
                    or bits == "".join(str(int(x)) for x in r["expected"])
                ),
                k,
            )
        c = totals.setdefault(g, Counter())
        c["n"] += 1
        c[status] += 1
        if status != "ok":
            need((status == "partial" and "artifact-repository" in diag) or not bits, k)
            continue
        need(len(bits) == 5 and not set(bits) - set("10") and "01" not in bits, k)
        c[bits] += 1
        for name, v in zip(
            ["context", "save", "restore", "write", "gain"], bits, strict=True
        ):
            c[name] += int(v)
    need(
        cases.keys() <= seen
        and {g: c["n"] for g, c in totals.items()}
        == {"cache": 75, "controls": 31, "reorder": 128, "primary": 797},
        "inventory",
    )
    need(
        totals["primary"]["restore"] == 410
        and totals["primary"]["gain"] == 238
        and totals["cache"]["outside"] == 75,
        "previous reference",
    )
    return dict(totals)


if __name__ == "__main__":
    a = P / "rows.jsonl"
    if len(sys.argv) == 3:
        blob = pack(map(Path, sys.argv[1:]))
        if not a.exists():
            with a.open("xb") as f:
                f.write(blob)
        need(a.read_bytes().splitlines()[1:] == blob.splitlines()[1:], "replay")
    for k, r in summarize(a.read_bytes()).items():
        print(k, r)
