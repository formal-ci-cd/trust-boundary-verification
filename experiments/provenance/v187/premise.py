"""Same fixed v186 pairs under three explicitly different assumptions."""

import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluate import digest, dump, need, one, panel, read


def main(d, b, audit):
    if not audit:
        d.mkdir()
    items = [i for i in panel() if i[0].startswith("v186")]
    out = {"binary": digest(b.read_bytes()), "inputs": len(items)}
    for mode in ("none", "input", "present"):
        root = d / mode
        if not audit:
            root.mkdir()
        args = () if mode == "none" else ("--assume-upload-" + mode,)
        with ThreadPoolExecutor(4) as pool:
            rows = dict(
                zip(
                    [i[0] for i in items],
                    pool.map(
                        lambda it, root=root, args=args: one(b, root, it, audit, args),
                        items,
                    ),
                    strict=True,
                )
            )
        out[mode] = {
            "unknown": {k: r["unknown"] for k, r in rows.items() if "unknown" in r},
            "mismatches": [
                k
                for k, r in rows.items()
                if "answers" in r and r["answers"] != r["expected"]
            ],
            "diagnostics": Counter(
                n for r in rows.values() for n in r.get("diagnostics", [])
            ),
        }
        print(mode, out[mode])
        p = root / "rows.json"
        if not audit:
            dump(p, rows)
        need(read(p.read_bytes()) == rows, "rows")
    p = d / "results.json"
    if not audit:
        dump(p, out)
    need(read(p.read_bytes()) == out, "summary")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
