"""Reconstruct all reported counts from measured bits. Keep the plan frozen."""

import sys
from collections import Counter, defaultdict
from pathlib import Path

from check208 import PIN, V, encode, read, registry, require, save, sha

P = Path(__file__).parent
MODES = ("one0", "two0", "one1", "two1")


def prediction(ops, gate, mode):
    # Only jobs remaining at C. Creation from an empty initial slot is no longer available.
    rest = ops[1:]
    n, r, k = (rest.count(x) for x in "NRK")
    split = mode.startswith("two")
    fixed = mode[-1] == "1"
    success = n <= (k if split else 0)
    failure = n > 0 or (r > 0 and (not fixed or (split and len(rest) > 1)))
    hit = gate == "all" or (success if gate == "success" else failure)
    empty = (gate == "success" and failure) or (gate == "failure" and success)
    old = (not fixed or r + k == 0) and (
        gate == "all" or (gate == "failure") == bool(n + r)
    )
    mixed = gate != "all" and success and failure
    all_three = (
        not fixed
        and gate == "failure"
        and mixed
        and (len(rest) > 1 if split else r + k > 1)
    )
    return {
        "initial": old,
        "empty": empty,
        "mixed": mixed,
        "all_three": all_three,
        "forced": hit and not empty,
        "blocked": not hit,
    }


def compact(rows, ref, previous=None):
    require(
        rows.keys() == {k + "-" + mode for k in ref for mode in ("one", "two")},
        "coverage",
    )
    out = {}
    for k in sorted(ref):
        for mode in ("one", "two"):
            obs = rows[k + "-" + mode]
            require(
                not obs["unknown"] and set(obs["answers"]) == {"0", "1"}, "incomplete"
            )
            if previous is not None:
                require(obs["model"] == previous[k][mode]["smv"], "v193 same model")
            for bit, answers in obs["answers"].items():
                require(
                    answers.keys() == ref[k]["expected"][mode + bit].keys(), "fields"
                )
                out.setdefault(k, {})[mode + bit] = "".join(
                    "1" if answers[x] else "0" for x in sorted(answers)
                )
    return out


def unpack(data, ref):
    require(data.keys() == ref.keys(), "population")
    out = {}
    for k, r in data.items():
        require(set(r) == set(MODES), "modes")
        out[k] = {}
        for label, bits in r.items():
            require(type(bits) is str and not set(bits) - set("01"), "bits")
            names = sorted(ref[k]["expected"][label])
            out[k][label] = dict(zip(names, [c == "1" for c in bits], strict=True))
    return out


def summarize(data, ref):
    original = read((V / "v193/observations.json").read_bytes())
    groups = defaultdict(Counter)
    changes = defaultdict(Counter)
    examples = defaultdict(list)
    mismatch = {}
    execution = 0
    logical = 0
    for k, record in sorted(data.items()):
        ops, gate = k.split("-")
        for label, obs in record.items():
            if obs != ref[k]["expected"][label]:
                mismatch[k + label] = [
                    x for x in obs if obs[x] != ref[k]["expected"][label][x]
                ]
            logical += len(obs)
            if label.endswith("0") or set(ops) & set("RK"):
                execution += len(obs)
            else:
                require(obs == record[label[:-1] + "0"], "fixed without deletion")
            expected = prediction(ops, gate, label)
            require(
                all(obs[x] == v for x, v in expected.items()), ("criterion", k, label)
            )
            hit = obs["initial"] or obs["other"]
            untouched = {i for i in range(len(ops)) if obs[f"origin{i}"]}
            require(untouched <= set(original[k][label]), "subsumption")
            require(
                hit == bool(untouched)
                and obs["initial"] == obs["origin0"]
                and obs["other"] == bool(untouched - {0}),
                "origin",
            )
            require(
                sum(obs[g] for g in ("mixed", "forced", "blocked")) == 1,
                "classification",
            )
            for typ in [label, label + "-" + str(len(ops))]:
                c = groups[typ]
                c["n"] += 1
                c["restored"] += hit
                c["global_but_not_after_C"] += bool(original[k][label]) and not hit
                c.update(
                    {x: int(v) for x, v in obs.items() if not x.startswith("origin")}
                )
        for bit in "01":
            a, b = record["one" + bit], record["two" + bit]
            same = all(a[x] == b[x] for x in a if x.startswith("origin"))
            for flag in ["mixed", "initial", "other", "empty", "all_three", "either"]:
                require(a[flag] <= b[flag], "projection")
            if not a["mixed"] and b["mixed"]:
                changes[bit]["new_mixed"] += 1
                if same:
                    changes[bit]["new_mixed_same_sources"] += 1
                    if original[k]["one" + bit] == original[k]["two" + bit]:
                        changes[bit]["also_same_global_sources"] += 1
                        examples[bit].append(k)
            if not a["all_three"] and b["all_three"]:
                changes[bit]["new_three"] += 1
    distinct = {
        k: sorted(
            {"".join(sorted(s.split("-")[0][1:])) + "-" + s.split("-")[1] for s in v}
        )
        for k, v in examples.items()
    }
    return {
        "counts": dict(groups),
        "changes": dict(changes),
        "also_same_global_sources": dict(examples),
        "without_permutations": distinct,
        "mismatch": mismatch,
        "logical": logical,
        "executed": execution,
    }


def main():
    ref = registry()
    require(sha(encode(ref)) == PIN, "plan")
    if len(sys.argv) > 1:
        rows = read((Path(sys.argv[1]) / "rows.json").read_bytes())
        previous = (
            read((Path(sys.argv[2]) / "rows.json").read_bytes())
            if len(sys.argv) > 2 and sys.argv[2] != "--record"
            else None
        )
        bits = compact(rows, ref, previous)
        if "--record" in sys.argv:
            save(P / "bits.json", bits)
        require(bits == read((P / "bits.json").read_bytes()), "raw")
    full = unpack(read((P / "bits.json").read_bytes()), ref)
    result = summarize(full, ref)
    if "--record" in sys.argv:
        save(P / "results.json", result)
    require(result == read((P / "results.json").read_bytes()), "summary")
    print(result["logical"], result["executed"], len(result["mismatch"]))
    for k in MODES:
        print(k, result["counts"][k])
    print(result["changes"], result["without_permutations"])


if __name__ == "__main__":
    main()
