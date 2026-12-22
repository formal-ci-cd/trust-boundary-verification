"""Read a small, versioned representation of the observed CTL truth tables."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v185"))
from compare185 import need, read


def changes():
    d = read((V / "v185/rows.json").read_bytes())
    a = read((V / "v181/results.json").read_bytes())
    passed = []
    n = 0
    for (k, x), (l, y) in combinations(d.items(), 2):
        if (
            sum(i != j for i, j in zip(x["dimension"], y["dimension"], strict=True))
            != 1
        ):
            continue
        if x["answer"]["branch"] == y["answer"]["branch"]:
            continue
        n += 1
        if (
            x["answer"]["separate"]
            and y["answer"]["separate"]
            and x["answer"]["write"] == y["answer"]["write"]
            and x["calls"] == y["calls"]
        ):
            passed.append((k, l))
    need(a["separate_only"] == ["c26-free", "c27-free"], "fixed-head contrast")
    print("v185", n, passed)
    need(n == 32 and len(passed) == 4, "v185 differences")


def summarize(rows):
    c = Counter()
    for k, v in rows.items():
        a = v["answers"]
        if k.startswith("c"):
            need(a == {"weak": True, "gap": False}, "weak and strong checkpoints")
            c["delete"] += 1
        elif k.startswith("dual"):
            forced = k.endswith("-1")
            need(
                a["ready_a"]
                and a["ready_b"]
                and a["ready_shared"]
                and a["ready_both"]
                and (a["ready_exclusive"] != forced),
                k,
            )
            c["forced" if forced else "free"] += 1
        else:
            need(a["ready"] and a["later"] and not a["both"], k)
            for tag in ("ready", "later"):
                need(
                    a["a"] == a[tag + "_a"]
                    and a["b"] == a[tag + "_b"]
                    and not a[tag + "_both"],
                    k,
                )
                need(
                    a[tag + "_shared"]
                    == a[tag + "_exclusive"]
                    == (tag == "ready" and a["a"] and a["b"]),
                    k,
                )
            if a["a"] and a["b"]:
                p = v["paths"]
                need(
                    p["prefix"]
                    and p["initial"]
                    and p["different"]
                    and p["width"] == 77,
                    k,
                )
                c["common"] += 1
            c["race"] += 1
            c["a"] += a["a"]
            c["b"] += a["b"]
    need(
        c
        == {
            "delete": 72,
            "forced": 12,
            "free": 12,
            "common": 12,
            "race": 24,
            "a": 16,
            "b": 16,
        },
        "counts",
    )
    print(c)


if __name__ == "__main__":
    data = Path(__file__).with_name("rows.json")
    if len(sys.argv) > 1:
        actual = read((Path(sys.argv[1]) / "rows.json").read_bytes())
        if "--record" in sys.argv:
            with data.open("x") as out:
                out.write(
                    "{\n"
                    + ",\n".join(
                        json.dumps(k) + ": " + json.dumps(v, sort_keys=True)
                        for k, v in sorted(actual.items())
                    )
                    + "\n}\n"
                )
        need(read(data.read_bytes()) == actual, "observations")
    summarize(read(data.read_bytes()))
    changes()
