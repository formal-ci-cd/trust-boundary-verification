"""Freeze controlled adjacent save/restore timing experiments."""

import json
import sys
from itertools import product
from pathlib import Path

from long_order import check, sha


def scenario(mode, dep, same, prior):
    out = "on: push\njobs:\n"
    if prior:
        out += """  base:
    runs-on: ubuntu-latest
    steps:
      - run: echo ready
"""
    for tag in ["source", "reader"]:
        needs = []
        if prior:
            needs.append("base")
        if tag == "reader" and dep == "later":
            needs.append("source")
        if tag == "source" and dep == "earlier":
            needs.append("reader")
        out += "  " + tag + ":\n    runs-on: ubuntu-latest\n"
        if needs:
            out += "    needs: [" + ", ".join(needs) + "]\n"
        out += "    steps:\n"
        if tag == "source":
            filename = (
                "      - run: |\n          mkdir -p out\n          echo amber > out/item.txt\n"
            )
            cache = (
                "      - uses: actions/cache"
                + ("/save" if mode == "explicit" else "")
                + "@v4\n        with:\n          path: out\n          key: demo\n"
            )
            out += filename + cache if mode == "explicit" else cache + filename
        else:
            out += (
                "      - uses: actions/cache/restore@v4\n        with:\n          path: out\n          key: "
                + ("demo" if same else "other")
                + "\n"
            )
    return out


def main(d):
    d.mkdir()
    rows = {}
    for m, x, s, p in product(
        ["explicit", "post"], ["parallel", "later", "earlier"], [True, False], [True, False]
    ):
        name = f"{m}-{x}-{int(s)}-{int(p)}"
        ok = x == "parallel"
        rows[name] = {
            "yaml": scenario(m, x, s, p),
            "mode": m,
            "shared": p,
            "same": s,
            "expect": {"both": ok, "change": ok and s, "reverse": False, "hit": ok and s},
        }
    check(len(rows) == 24, "controls")
    dest = d / "design.json"
    dest.write_text(json.dumps(rows, sort_keys=True, indent=2))
    print(sha(dest))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
