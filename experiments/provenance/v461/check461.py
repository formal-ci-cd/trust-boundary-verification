"""Check the mapping against v425's stored 20-bit vectors and count distinguishable pairs."""

import gzip
import json
from collections import Counter, defaultdict
from hashlib import sha256

from forecast461 import D, V, need, plan, read, register, rows, template

PIN = "b41bd759d9197cf16ef35e2623a7a05f4d966af0ce34cbdd01f0663b2c4316ee"
ARCHIVES = {
    "pilot": "6cec01ae785bbcc74cdee20111138562e908ad6af4088762c78a4b93ceb61aaf",
    "rest": "6fad18ef0e3b4885c2c70cb74d92a996c320d854cbe10b61b7e16496a706da20",
}


def to20(exact):
    answer = []
    for bits in (exact[:8], exact[8:]):
        choices = {i for i, bit in enumerate(bits) if bit == "1"}
        exists = [any(m & n == n for m in choices) for n in (1, 2, 4, 3, 5, 6, 7)]
        # The initial settings do not constrain scheduling in this particular panel.
        answer.extend([bool(choices), *exists, 0 in choices, exists[0] and exists[1]])
    return "".join(str(int(flag)) for flag in answer)


def comparison(groups):
    def pairs(n):
        return n * (n - 1) // 2

    return {
        "before": len(groups),
        "refined": sum(map(len, groups.values())),
        "equal_pairs": sum(pairs(sum(v.values())) for v in groups.values()),
        "new_differences": sum(
            pairs(sum(v.values())) - sum(pairs(n) for n in v.values()) for v in groups.values()
        ),
    }


def audit():
    raw = (D / "registered.json").read_bytes()
    need(sha256(raw).hexdigest() == PIN, "registration")
    data, old48 = {}, defaultdict(Counter)
    labels = sorted(read((V / "v409/labels.json").read_bytes()))
    checked = set()
    for i, model, previous, exact in rows():
        data[i] = model, exact
        old48[previous][exact] += 1
        if previous in checked:
            continue
        checked.add(previous)
        flags = dict(zip(labels, previous, strict=True))
        for p in ("saved", "sent"):
            base = "no_boundary_outcome_" + p
            need(flags[base] == flags["j4_done"] == flags["no_pr_object_restored"]
                 and flags[base + "_yes"] == flags["to_failure"]
                 and flags[base + "_no"] == flags["to_success"]
                 and flags[base + "_entry_stuck"] == flags["j4_failed"] == flags["joint"] == "0",
                 (i, base))
    need(register(data) == read(raw), "forecast changed")
    prior = plan()
    pilot = set(prior["pilot"])
    old20 = defaultdict(Counter)
    examples = {}
    for stage, pin in ARCHIVES.items():
        p = V / "v425" / (stage + ".json.gz")
        need(sha256(p.read_bytes()).hexdigest() == pin, stage)
        stamp = sha256()
        indices = [i for i in data if (i in pilot) == (stage == "pilot")]
        with gzip.open(p) as stream:
            for i, line in zip(indices, stream, strict=True):
                idx, bits = read(line)
                model, exact = data[i]
                need(idx == i and bits == to20(exact), ("old 20", i))
                stamp.update(template.encode([idx, model, bits]))
                old20[bits][exact] += 1
                examples.setdefault(exact, i)
        need(stamp.hexdigest() == prior["phases"][stage]["sha"], stage)
    return {
        "models": len(data), "old20": comparison(old20), "old48": comparison(old48),
        "old20_to_exact": dict(old20), "first_index": examples,
    }


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True, indent=2))
