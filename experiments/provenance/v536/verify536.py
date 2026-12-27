"""Check fixed D3/D4 summaries, optionally recounting three private replay directories."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v532"))
from verify532 import ARMS, check, private, require


def read(p):
    return json.loads(p.read_bytes())


def audit(work, summary):
    require(read(work / "pairs-fixed/summary.json") == summary, "wrong replay")
    require(
        hashlib.sha256((work / "workflow-smv").read_bytes()).hexdigest()
        == summary["tools"][0],
        "binary",
    )
    pairs = private(work / "pairs-fixed")
    roots = read(work / "roots/results.json")
    for name, row in roots.items():
        for arm, trial in row.items():
            if trial["status"] == "flat":
                for attr, file in (
                    ("model", "model.smv"),
                    ("mapping", "model.smv.map.json"),
                ):
                    require(
                        hashlib.sha256(
                            (work / "roots" / name / arm / file).read_bytes()
                        ).hexdigest()
                        == trial[attr],
                        "root digest",
                    )
    return work, roots, pairs


def delta(p, q):
    w, roots, pairs = p
    z, new, other = q
    require(roots.keys() == new.keys() and pairs.keys() == other.keys(), "population")
    counts = Counter()
    for key, arms in roots.items():
        require(arms.keys() == new[key].keys(), "root arms")
        for arm, x in arms.items():
            y = new[key][arm]
            require(x["status"] == y["status"], "changed flat state")
            site = Path("roots") / key / arm
            require(
                (w / site / "input.yml").read_bytes()
                == (z / site / "input.yml").read_bytes(),
                "root input",
            )
            if x["status"] != "flat":
                counts[arm + "/rejected"] += 1
                continue
            require(x["model"] == y["model"], "changed SMV")
            counts[arm + "/identical"] += 1
            if x["mapping"] != y["mapping"]:
                raw = [
                    (a / site / "model.smv.map.json")
                    .read_bytes()
                    .replace((a.name + "/").encode(), b"REPLAY/")
                    for a in (w, z)
                ]
                require(raw[0] == raw[1], "map delta beyond directory")
                counts[arm + "/relocated_map"] += 1
    for key, r in pairs.items():
        s = other[key]
        require(
            all(
                r[n] == s[n] for n in ("pair", "files", "coordinates", "flags", "prior")
            ),
            "changed inputs",
        )
        for arm in ARMS:
            x, y = r[arm], s[arm]
            state = "rejected"
            if x["status"] == "flat":
                require(
                    y["status"] == "flat" and x["model"] == y["model"], "pair changed"
                )
                state = "identical"
            elif y["status"] == "flat":
                state = "new"
            counts[arm + "/" + state] += 1
    return dict(counts)


def run(paths):
    docs = [
        read(p)
        for p in [V / "v532/summary.json", D / "after-policy.json", D / "release.json"]
    ]
    require(len({d["tools"][1] for d in docs}) == 1, "solver")
    require(
        docs[-1]["tools"][0] == read(V / "v531/records.json")["compiler"],
        "cross-study compiler",
    )
    for i, d in enumerate(docs):
        check(d)
        for key in (
            "sample",
            "sample_units",
            "report_units",
            "pooled_identity_only",
            "reports",
        ):
            require(d[key] == docs[0][key], key)
        require(
            {k: v for k, v in d["roots"].items() if k != "errors"}
            == {k: v for k, v in docs[0]["roots"].items() if k != "errors"},
            "roots changed",
        )
        require(
            d["roots"]["errors"] == {"external": 6, "jobs": 2, "matrix": 20, "other": 1}
            if i < 2
            else d["roots"]["errors"]
            == {"external": 6, "jobs": 2, "matrix": 19, "other": 1, "outputs": 1},
            "refusals",
        )
        for arm in ARMS:
            value = (16 if arm == "bare" else 19) + (2 if i else 0)
            t = d["trials"]
            require(
                t[f"sample/all/{arm}/flat"] == value
                and t[f"registry/all/{arm}/flat"] == 6,
                arm,
            )
        require(t["sample/pull_request/external/flat"] == (14 if i else 12), "PR")
    if paths:
        a, b, c = [audit(p, d) for p, d in zip(paths, docs, strict=True)]
        return [delta(a, b), delta(b, c), delta(a, c)]
    return read(D / "deltas.json")


if __name__ == "__main__":
    results = run(list(map(Path, sys.argv[1:])))
    for i, r in enumerate(results):
        expected = {
            "plain/identical": 971,
            "plain/rejected": 29,
            "composite/identical": 20,
            "composite/rejected": 60,
            "plain/relocated_map": 35,
            "composite/relocated_map": 3,
        }
        for arm in ARMS:
            full = 24 if arm == "bare" else 27
            gain = 0 if i == 1 else 2
            expected[arm + "/identical"] = full - gain
            expected[arm + "/rejected"] = 29 - full
            if gain:
                expected[arm + "/new"] = gain
        require(r == expected, (i, r))
    if len(sys.argv) > 1:
        print(json.dumps(results, sort_keys=True, indent=2))
    else:
        print(
            "D3 flat 971/1000, same revision 19 -> 21 -> 21 / 23. D4 6/6 flattened, independent labels 0."
        )
