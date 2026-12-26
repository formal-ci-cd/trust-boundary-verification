"""Verify measured responses against pre-execution commitments. Count files, pairs and SMVs separately."""

import gzip
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v470", "v473", "v468", "v471", "v469")]
import archive470
import archive473
import inputs468 as left
import inputs471 as right
from pairs468 import legacy, pairs
from relations469 import SWAPS, closure, renamed
from trial470 import encode, read, require, sha, signature


def scope(which):
    source, archive = (left, archive470) if which == "base" else (right, archive473)
    data, models, counts = archive.measured()
    for group in ("pilot", "rest"):
        doc = read(gzip.decompress((archive.D / (group + ".json.gz")).read_bytes()))
        summary = doc["report"]["summary"] if which == "base" else doc["summary"]
        require(
            not summary["issues"] and all(r[3] == 178 for r in doc["rows"]),
            "raw question count",
        )
    pilot = set(source.PILOT_IDS)
    visited = set()
    signature_sets = [set() for _ in range(4)]
    prediction = sha256()
    corpus = sha256()
    for i, (x, m) in enumerate(zip(data, models, strict=True)):
        a = source.at(i)
        require(source.index(*a) == i and x is not None and m is not None, i)
        k = source.key(*a)
        require(k not in visited, k)
        visited.add(k)
        y = source.inputs(*a)
        sig = signature(y)
        if which == "base":
            prediction.update(encode([i, x]))
            corpus.update(encode([i, k, sig, i in pilot]))
        else:
            prediction.update(encode([i, sig, x]))
        s, d = sha(y["source.yml"]), sha(y["reader.yml"])
        for vals, v in zip(signature_sets, [s, d, (s, d), sig], strict=True):
            vals.add(v)
    n = source.TOTAL
    require(
        len(visited) == len(data) == len(signature_sets[-1]) == n
        and counts["inputs"] == n
        and counts["compared"] == n * 75
        and counts["queries"] == n * 178,
        which,
    )
    if which == "base":
        old = read((V / "v470/registration.json").read_bytes())
        require(
            corpus.hexdigest() == old["inputs"]
            and prediction.hexdigest() == old["answers"],
            "base commitment",
        )
    else:
        old = read((V / "v473/registered.json").read_bytes())
        require(
            prediction.hexdigest() == old["inputs_and_predictions"],
            "additional commitment",
        )
    return data, models, signature_sets


def counts(x, h, s):
    models = {}
    for answer, m in zip(x, h, strict=True):
        require(models.setdefault(m, answer) == answer, "same SMV")
    return dict(
        zip(
            ("source", "receiver", "yaml_pairs", "input_settings"),
            map(len, s),
            strict=True,
        )
    ) | {
        "models": len(models),
        "primary": dict(Counter(row[:3] for row in x)),
        "per_model": dict(Counter(row[:3] for row in models.values())),
    }


def check():
    a, h, s = scope("base")
    b, t, f = scope("more")
    return {
        "base": counts(a, h, s),
        "extra": counts(b, t, f),
        "pooled": counts(a + b, h + t, [p | q for p, q in zip(s, f, strict=True)]),
    }


def image(i, perm):
    dag, modes, split, fixed, allow, reader = left.at(i)
    if modes == "NNNN":
        split = "0"
    return left.index(
        renamed(closure(dag), perm),
        "".join(modes[j] for j in perm),
        split,
        fixed,
        allow,
        reader,
    )


def reductions():
    data, models, _ = archive470.measured()
    old = {v: legacy(v) for v in set(data)}
    transforms = [
        tuple(image(j, p) for j in range(left.TOTAL)) for p in ((0, 1, 2, 3), *SWAPS)
    ]
    counts = {}
    for k in ("order", "allow", "split", "no_overwrite", "redundant"):
        by_model = {}
        by_shape = {}
        for i, j in pairs(k):
            x, y = data[i], data[j]
            label = "same" if x == y else "old" if old[x] != old[y] else "extra"
            if models[i] == models[j]:
                require(label == "same", k)
                continue
            require(by_model.setdefault((models[i], models[j]), label) == label, k)
            u, v = min((m[i], m[j]) for m in transforms)
            if u == v:
                require(label == "same", k)
                continue
            require(by_shape.setdefault((u, v), label) == label, k)
        counts[k] = {
            "SMV": dict(Counter(by_model.values())),
            "representatives": dict(Counter(by_shape.values())),
        }
    return counts


if __name__ == "__main__":
    report = {"counts": check(), "reductions": reductions()}
    path = D / "report.json"
    if sys.argv[1:] == ["--write"]:
        with path.open("xb") as f:
            f.write(encode(report))
    require(read(path.read_bytes()) == report, "saved report")
    print(report)
