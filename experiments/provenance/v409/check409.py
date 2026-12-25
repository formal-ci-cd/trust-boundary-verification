"""Join by input, then by raw model. Equal models must agree on each of the 48 named results."""

import json
import lzma
import math
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v388"))
from check388 import originals, read
from replay409 import BIN, D, V, membership, need, sha, template

FIXED = {
    "ledger.json.xz": "7009fa381492c14136c64e570c4f21fc46fd6c3da31a55d095930a5261f8a219",
    "graphs.jsonl.xz": "5aac6366f7de8f821e77858017ebd22e44218a3ecdb43d9116994b58a6514f5d",
}


def graph_table(labels):
    for n, stamp in FIXED.items():
        need(sha((V / "v398" / n).read_bytes()) == stamp, "archives")
    ids = read(lzma.decompress((V / "v398/ledger.json.xz").read_bytes()))["models"]
    rows = {}
    with lzma.open(V / "v398/graphs.jsonl.xz") as stream:
        for k, line in zip(sorted(ids), stream, strict=True):
            r = read(line)
            need(ids[k][2:5] == [r["model"], r["probe"], r["log"]], "hashes")
            a = r["answers"]
            need(
                sorted(a) == labels
                and all(type(v) is int and v in (0, 1) for v in a.values()),
                "answers",
            )
            rows[k] = [
                "".join(str(a[n]) for n in labels),
                r["model"],
                r["mapping"],
                r["probe"],
            ]
    return rows


def compare(scope, r, seen):
    bits, raw, _, _ = r
    need(seen.setdefault(raw, bits) == bits, ("different results", scope))


def calculate():
    base = originals()
    labels, _, full, old = membership("full")
    g = graph_table(labels)
    need({k for k, _, more in full if more} == g.keys(), "panel")
    seen = {}
    for t in [base["direct"], base["ancestors"], g]:
        for k, r in t.items():
            compare(k, r, seen)
    for k in old & g.keys():
        r = base["direct"][k]
        need(r[:3] == g[k][:3] and r[3] != g[k][3], k)
    info = {
        "shared_keys": len(old & g.keys()),
        "distinct_models": len(seen),
        "model_questions": 48 * len(seen),
        "model_answer_patterns": len(set(seen.values())),
        "prior_rows": 2 * len(old) + len(g),
        "groups": {},
    }
    for phase in ("pilot", "full"):
        jobs = membership(phase)[2]
        h = sha256()
        for k, flag, extra in jobs:
            row = base["ancestors" if flag else "direct"][k] if k in old else g[k]
            h.update(
                template.encode(
                    [
                        k,
                        flag,
                        row[1],
                        row[2],
                        row[3] if k in old else None,
                        g[k][3] if extra else None,
                    ]
                )
            )
        info["groups"][phase] = {
            "jobs": len(jobs),
            "rows_sha": h.hexdigest(),
            "stage": phase,
            "bin": BIN,
        }
    return info


def verify(receipt, expected, root=None):
    r = receipt.copy()
    t = r.pop("seconds")
    need(math.isfinite(t) and t > 0 and r == expected, "run")
    if root:
        h = sha256()
        with (root / "hashes.jsonl").open("rb") as f:
            for n, line in enumerate(f, 1):
                h.update(line)
        need(n == r["jobs"] and h.hexdigest() == r["rows_sha"], "actual rows")


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        print(json.dumps(calculate(), indent=2, sort_keys=True))
    else:
        x = read((D / "registered.json").read_bytes())
        if len(sys.argv) > 1:
            p = Path(sys.argv[1])
            r = read((p / "run.json").read_bytes())
            verify(r, x["groups"][p.name], p)
            print(r)
        else:
            need(x == calculate(), "commitment")
            for n in ("pilot", "full"):
                verify(read((D / (n + ".json")).read_bytes()), x["groups"][n])
            print(x)
