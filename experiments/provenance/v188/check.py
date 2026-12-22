"""Reconcile two distinct versions, including failed conversions."""

import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v187"))
from evaluate import dump, need, panel, read


def hashed(f):
    return sha256(f.read_bytes()).hexdigest()


def report(pre, post):
    old = read((pre / "first/rows.json").read_bytes())
    current = read((post / "comparison/rows.json").read_bytes())
    need(old.keys() == current.keys() == {k for k, *_ in panel()}, "membership")
    unchanged = Counter()
    rows = {}
    for k, files, target, g, expected in panel():
        d = pre / "first" / k
        w = post / "comparison" / k
        need(
            all(
                (d / n).read_bytes() == (w / n).read_bytes() == content
                for n, content in files.items()
            ),
            k,
        )
        if k.startswith("c"):
            for name in [
                "objects.smv",
                "generations.smv",
                "objects.smv.map.json",
                "generations.smv.map.json",
            ]:
                unchanged[name] += hashed(d / name) == hashed(w / name)
            continue
        responses = {}
        for label, root in [("pre", pre / "pre"), ("post", post / "premises")]:
            for condition in ["none", "input", "present"]:
                r = read((root / condition / "rows.json").read_bytes())[k]
                if "unknown" in r:
                    need(
                        "no-object-candidate"
                        in (root / condition / k / "objects.log").read_text(),
                        k,
                    )
                    responses[label + "_" + condition] = "unknown"
                    continue
                need(r["expected"] == expected, k)
                if condition == "none":
                    need(
                        r["answers"]
                        == ({"pre": old, "post": current}[label][k]["answers"]),
                        k,
                    )
                responses[label + "_" + condition] = [
                    n for n, v in r["answers"].items() if v != expected[n]
                ]
        rows[k] = responses
    return {"controls": unchanged, "new": rows}


if __name__ == "__main__":
    p = Path(__file__).with_name("results.json")
    r = report(Path(sys.argv[1]), Path(sys.argv[2]))
    if "--record" in sys.argv:
        dump(p, r)
    need(read(p.read_bytes()) == r, "recount")
    print(r["controls"], Counter(str(x["post_none"]) for x in r["new"].values()))
