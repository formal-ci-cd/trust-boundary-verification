"""Recount the four-actor ledger, aggregate comparison and one-factor variations independently."""

import gzip
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v470", "v469", "v468", "v473", "v471")]
import archive470
import archive473
from inputs468 import at, encode, key
from inputs471 import VARIANTS, index
from pairs468 import legacy, pairs
from relations469 import check
from trial470 import require


def frequencies(data):
    return dict(Counter(x[:3] if x is not None else "unknown" for x in data))


def stats(data, hashes):
    observed = {}
    for answer, digest in zip(data, hashes, strict=True):
        if answer is None:
            continue
        require(
            observed.setdefault(digest, answer) == answer,
            "same model, different answers",
        )
    return {
        "settings": len(data),
        "models": len(observed),
        "totals": frequencies(data),
        "unique": frequencies(observed.values()),
        "profiles": len(set(observed.values())),
    }


def contrast(left, right, lh, rh, indices, old):
    totals = Counter()
    examples = {}
    for i, j in indices:
        totals["pairs"] += 1
        a, b = left[i], right[j]
        if a is None or b is None:
            totals["unknown"] += 1
            continue
        totals["identical_model"] += lh[i] == rh[j]
        totals["unchanged"] += a == b
        if a != b:
            kind = (
                "main"
                if a[2] != b[2]
                else "aggregate"
                if a[:3] != b[:3]
                else "old"
                if old[a] != old[b]
                else "extra"
            )
            totals[kind] += 1
            examples.setdefault(kind, [i, j])
            if kind == "main":
                totals["loss" if b[2] == "0" else "gain"] += 1
    return {"counts": dict(totals), "first": examples}


def baseline():
    base, hashes, totals = archive470.measured()
    reg = json.loads((V / "v470/registration.json").read_bytes())
    h = sha256()
    for i, x in enumerate(base):
        if x is not None:
            h.update(encode([i, x]))
    old = {x: legacy(x) for x in set(base) - {None}}
    details = {
        t: contrast(base, base, hashes, hashes, pairs(t), old)
        for t in ("order", "redundant", "allow", "split", "no_overwrite")
    }
    return {
        "raw": stats(base, hashes),
        "counts": dict(totals),
        "matches": h.hexdigest() == reg["answers"],
        "pairs": details,
        "relations": check(base) if None not in base else None,
    }


def additional():
    base, hashes, _ = archive470.measured()
    more, models, counts = archive473.measured()
    independent = gzip.decompress((V / "v472/independent472.json.gz").read_bytes())
    require(
        sha256(independent).hexdigest()
        == "0d0efbd47157479b81109eba8c76b2079f88355cb2fabd2bde417242d03b1539",
        "independent",
    )
    ref = json.loads(independent)
    profiles = {}
    tagged = {"SFrw-u": (base[::2], hashes[::2])}
    for offset, variant in enumerate(VARIANTS):
        require(index(0, *variant) == offset, "variant")
        tagged["-".join(variant)] = (more[offset::3], models[offset::3])
    independent_diffs = Counter()
    errors = []
    for tag, (data, ids) in tagged.items():
        require(len(data) == len(ref) == 69504, tag)
        profiles[tag] = stats(data, ids)
        for j, x in enumerate(data):
            if x is None:
                continue
            expected = ref[str(2 * j)][tag]
            if x[:3] != expected:
                errors.append([2 * j, tag, expected, x[:3]])
                independent_diffs[tag] += 1
    old = {v: legacy(v) for v in (set(more) | set(base)) - {None}}
    comparisons = {}
    for a, b in [
        ("SFrw-u", "SFwr-u"),
        ("SFrw-1", "SFwr-1"),
        ("SFrw-u", "SFrw-1"),
        ("SFwr-u", "SFwr-1"),
    ]:
        x, h = tagged[a]
        y, k = tagged[b]
        result = contrast(x, y, h, k, ((j, j) for j in range(len(x))), old)
        result["first"] = {
            z: key(*at(pair[0] * 2)) for z, pair in result["first"].items()
        }
        comparisons[a + " -> " + b] = result
    return {
        "totals": dict(counts),
        "profiles": profiles,
        "independent_diff": dict(independent_diffs),
        "first_errors": errors[:5],
        "contrasts": comparisons,
    }


if __name__ == "__main__":
    for group in sys.argv[1:] or ("baseline", "additional"):
        output = {"baseline": baseline, "additional": additional}[group]()
        destination = D / f"{group}.json"
        if destination.exists():
            require(json.loads(destination.read_bytes()) == output, group)
        else:
            with destination.open("x") as f:
                json.dump(output, f, indent=2, sort_keys=True)
        print(
            group,
            output.get("counts", output.get("totals")),
            output.get("independent_diff", output.get("matches")),
        )
