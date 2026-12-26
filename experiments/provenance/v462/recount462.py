"""Recount only the four measured data sets. No imports from the compiler or prediction scripts."""

import gzip
import json
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]
ENDS = ("empty", "G", "P", "GP", "M", "GM", "PM", "GPM")
BASE = ("gain", "plain", "missing", "both_received", "gain_missing", "plain_missing", "three", "stuck")


def archive(number):
    data, pins = {}, {}
    for part in ("pilot", "rest"):
        path = V / f"v{number}/{part}.json.gz"
        raw = path.read_bytes()
        doc = json.loads(gzip.decompress(raw))
        pins[path.name] = sha256(raw).hexdigest()
        assert not data.keys() & doc["rows"].keys()
        data.update(doc["rows"])
    return data, pins


@lru_cache
def names_hash(n):
    labels = ["no_pr_artifact_boundary", "no_pr_object_restored", "no_pr_object_restored_contents_write"]
    for i in range(n):
        for phase in ("saved", "sent"):
            key = f"no_delivery_object_{i}_{phase}"
            labels += [key, key + "_same_initial", *(key + "_entry_" + s for s in BASE)]
    return sha256((json.dumps(sorted(labels), separators=(",", ":")) + "\n").encode()).hexdigest()


def masks(bits):
    return [name for name, bit in zip(ENDS, bits, strict=True) if bit == "1"]


def validate(before, extra):
    # Reconstruct 9 old flags for each phase. Sharing an initial state is a separate question.
    assert set(before + extra) <= {"0", "1"}
    for start in range(0, len(extra), 8):
        old = before[start // 8 * 10:][:10]
        options = masks(extra[start:start+8])
        choices = [set(x) for x in options if x != "empty"]
        flags = [bool(options), *(any(set(chars) <= s for s in choices)
                 for chars in ("GP", "G", "GM", "M", "P", "PM")), "empty" in options, "GPM" in options]
        assert old[:9] == "".join(str(int(b)) for b in flags)
        assert old[1] <= old[9] <= min(old[2], old[5])


def pairs(counts):
    return sum(n * (n - 1) // 2 for n in counts.values())


def describe(values):
    old, exact, both = Counter(a for a, _ in values), Counter(b for _, b in values), Counter(values)
    splits = Counter(a for a, _ in both)
    return {"n": len(values), "old": len(old), "exact_only": len(exact), "combined": len(both),
            "split_classes": sum(n > 1 for n in splits.values()),
            "old_tied_pairs": pairs(old), "newly_distinct": pairs(old) - pairs(both),
            "lost_if_replaced": pairs(exact) - pairs(both)}


def counts(rows):
    inputs = [(a, b) for a, b, _ in rows.values()]
    generations = [(a[i*20:][:20], b[i*16:][:16]) for a, b in inputs for i in range(len(b)//16)]
    result = {"inputs": describe(inputs), "generations": describe(generations)}
    # The first 10 bits are saved, the next 10 are sent. Distinguish opportunity from receipt.
    assert all(a[0] >= a[10] and a[2] == a[12] and a[5] == a[15] for a, _ in generations)
    result["sent_generations"] = describe([(a, b) for a, b in generations if a[10] == "1"])
    result["receivable_generations"] = describe([(a, b) for a, b in generations if "1" in (a[2], a[5])])
    for i, tag in enumerate(("saved", "sent")):
        vals = [(a[i*10:][:10], b[i*8:][:8]) for a, b in generations]
        live = [(a, b) for a, b in vals if a[0] == "1"]
        result[tag] = {**describe(vals), "reached": describe(live), "not_reached": len(vals) - len(live),
                       "stuck": sum(b[0] == "1" for _, b in live),
                       "multi_sets": sum(b.count("1") > 1 for _, b in live)}
        if i == 0:
            result["saved_generations"] = describe([(a, b) for a, b in generations if a[0] == "1"])
    return result


def contrast(rows, change):
    observed, unique, examples = Counter(), defaultdict(set), {}
    self_pairs = 0
    for key, (old, exact, model) in sorted(rows.items()):
        other = change(key)
        if other == key:
            continue
        old2, exact2, model2 = rows[other]
        label = "old_change" if old != old2 else "new_only" if exact != exact2 else "same"
        observed[label] += 1
        self_pairs += model == model2
        unique[tuple(sorted((model, model2)))].add(label)
        if label == "new_only":
            diff = {}
            for start in range(0, len(exact), 8):
                l, r = exact[start:start+8], exact2[start:start+8]
                if l != r:
                    tag = f"{start//16}:" + ("saved" if start % 16 == 0 else "sent")
                    diff[tag] = [masks(l), masks(r)]
            examples[key] = [other, diff]
    assert all(len(labels) == 1 for labels in unique.values())
    different = Counter(next(iter(labels)) for (a, b), labels in unique.items() if a != b)
    return {"pairs": sum(observed.values()), "raw": observed, "sha_pairs": len(unique),
            "raw_identical_model": self_pairs, "sha_self_pairs": sum(a == b for a, b in unique),
            "distinct_sha_endpoints": different, "changed_points": sum(len(x[1]) for x in examples.values()),
            "examples": examples}


def split(k):
    a, b, bits, c, d = k.split("-")
    return "-".join([a, b, "1" + bits[1:], c, d])


def compute():
    docs, pins = {}, {}
    for n in (433, 444, 455, 456):
        docs[n], pins[n] = archive(n)
    assert docs[455].keys() == docs[456].keys() == {f"v{src}/{k}" for n, src in
                                                       ((433, 431), (444, 442)) for k in docs[n]}
    summary = {"sha256": pins}
    for number, prefix, nrows in [(433, "v431", 4608), (444, "v442", 768)]:
        inputs, models, new_hash = {}, {}, {}
        old = docs[number]
        assert len(old) == len({r["inputs"] for r in old.values()}) == nrows
        for k, r in old.items():
            name = f"{prefix}/{k}"
            a, b = docs[455][name], docs[456][name]
            assert "unknown" not in r and r["diagnostics"] == ["cache-inventory-closed"]
            assert len(a) == 4 and len(b) == 6 and a[0] == b[0] == r["model"] and a[-1] == b[-1]
            assert all(len(bytes.fromhex(v)) == 32 for v in (*a[:3], *b[:4], r["log"], r["probe"]))
            n = len(a[-1]) // 16
            assert n in (2, 3) and len(a[-1]) == 16*n and len(r["bits"]) == 20*n+3
            assert r["names"] == names_hash(n)
            validate(r["bits"], a[-1])
            record = inputs[k] = (r["bits"], a[-1], r["model"])
            assert models.setdefault(r["model"], record) == record
            assert new_hash.setdefault(r["model"], b[1]) == b[1]
        assert len(set(new_hash.values())) == len(models)
        old_bits = sum(len(row[0]) for row in inputs.values())
        exact_bits = sum(len(row[1]) for row in inputs.values())
        token = contrast(inputs, lambda s: s[:-1]+"u" if s.endswith("-0") else s)
        token["example"] = next(iter(token.pop("examples").items()))
        result = summary[prefix] = {"raw": counts(inputs), "by_model": counts(models), "token_0_u": token,
                                    "old_bits": old_bits, "exact_bits": exact_bits}
        if number == 444:
            result["split"] = contrast(inputs, split)
    return summary


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Run without -O")
    print(json.dumps(compute(), sort_keys=True, ensure_ascii=False, indent=2))
