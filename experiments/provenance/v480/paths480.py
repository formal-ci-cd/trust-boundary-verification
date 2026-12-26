"""Compare full original witnesses and pinned-input witnesses by state and by input."""

import gzip
import re
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v490"))
from archive490 import delta, encode, expand, fingerprint, normalize, read, require, sha


def panel(n):
    return {
        k: (g, r)
        for g in ("pilot", "rest")
        for k, r in read((V / f"v{n}/{g}.json").read_bytes())["rows"].items()
    }


def pack(old, new):
    rows = {}
    for name, (g, r) in panel(480).items():
        if "unknown" in r:
            continue
        h, t = panel(495)[name]
        both = []
        for d, filename, ledger in (
            (old / g / name, "call.log", r),
            (new / h / name, "pin.json", t),
        ):
            m = (d / "pair.smv.map.json").read_bytes()
            payload = (d / filename).read_bytes()
            require(
                sha(m) == r["mapping"] == t["mapping"]
                and sha(payload) == ledger["log"]
                and sha((d / "pair.smv").read_bytes()) == r["model"] == t["model"],
                name,
            )
            [w] = read(payload)["witnesses"]
            xs, us, loops = normalize(w["states"], read(m))
            require(not loops, name)
            both.append([delta(xs), delta(us)])
        rows[name] = both
    return rows


def check(doc):
    a, b, full = map(panel, [480, 495, 477])
    require(
        a.keys() == b.keys() == full.keys()
        and doc.keys() == {n for n, (_, v) in a.items() if "unknown" not in v},
        "cohort",
    )
    counts = Counter()
    differing_fields = Counter()
    for n, (_, r) in a.items():
        t = b[n][1]
        require(all(r[k] == t[k] == full[n][1][k] for k in ("mapping", "model")), n)
        if n not in doc:
            require(r["unknown"] == "timeout", n)
            counts.update(censored=1)
            continue
        (xs, us), (ys, vs) = [tuple(map(expand, z)) for z in doc[n]]
        path = t["paths"]["no_pr_artifact_boundary"]
        require(
            len(xs)
            == len(ys)
            == 1 + len(us)
            == 1 + len(vs)
            == 1 + r["steps"]
            == 1 + path[0],
            n,
        )
        require(
            fingerprint(xs, us) == r["xml"]
            and fingerprint(ys, vs) == path[4]
            and sha(encode(ys)) == path[2]
            and sha(encode(vs)) == path[3],
            n,
        )
        require(xs == ys and r["route"] == t["route"], n)
        for i, (left, right) in enumerate(zip(us, vs, strict=True)):
            require(left.keys() == right.keys() and left["actor"] == right["actor"], n)
            for key, value in left.items():
                if value == right[key]:
                    continue
                m = re.fullmatch(r"(choice|artifact_delete)_j([0-9]+)_(s[0-9]+)", key)
                require(m is not None, key)
                op, j, step = m.groups()
                if left["actor"] != str(int(j) + 1):
                    reason = "different_job"
                elif xs[i]["pc_j" + j] != step:
                    reason = "different_step"
                else:
                    require(
                        xs[i + 1][f"outcome_j{j}_{step}"] == "v736b6970706564"
                        and xs[i + 1][f"conclusion_j{j}_{step}"] == "v736b6970706564",
                        (n, i, key),
                    )
                    reason = "skipped"
                differing_fields[op, reason] += 1
        counts.update(
            pairs=1,
            routes=int(r["route"] == t["route"]),
            states=int(xs == ys),
            actions=int(us == vs),
            steps=len(us),
            same_inputs=sum(l == q for l, q in zip(us, vs, strict=True)),
            shorter=int(t["elapsed_ms"] < r["elapsed_ms"]),
        )
    print(counts, differing_fields)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(gzip.decompress((D / "paths.json.gz").read_bytes())))
    else:
        work, old, new = map(Path, sys.argv[1:])
        doc = pack(old, new)
        p = work / "paths.json.gz"
        with p.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
        check(read(gzip.decompress(p.read_bytes())))
