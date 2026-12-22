"""Test the closed-form criterion against actual NuSMV answers as well as the enumerator."""

import sys
from collections import Counter
from pathlib import Path

from runner import PIN, encode, read, registry, require, save, sha, summarize


def criterion(ops, gate, split, fixed):
    n, r, k = (ops.count(x) for x in "NRK")
    if gate == "all":
        return True
    if gate == "success":
        return n <= 1 + int(split) * k
    if gate == "failure":
        return len(ops) >= 2 and (n > 0 or ((split or not fixed) and r > 0))
    raise ValueError(gate)


def calculate(rows):
    out = {}
    for n in range(1, 5):
        for bit in "01":
            families = set()
            changed = set()
            counts = Counter()
            for key, obs in rows.items():
                kinds, gate = key.split("-")
                if len(kinds) != n:
                    continue
                case = ("".join(sorted(kinds)), gate)
                families.add(case)
                for mode in ("one", "two"):
                    actual = bool(obs[mode + bit])
                    expected = criterion(kinds, gate, mode == "two", bit == "1")
                    require(actual == expected, (key, mode, bit))
                    counts["targets"] += 1
                a, b = obs["one" + bit], obs["two" + bit]
                counts["pairs"] += 1
                require(set(a) <= set(b), "lost")
                if bool(a) != bool(b):
                    changed.add(case)
                    counts["changed"] += 1
            out[f"{n}_{bit}"] = {
                "counts": counts,
                "classes": len(families),
                "diff": sorted("-".join(c) for c in changed),
            }
    return out


def check():
    p = Path(__file__).resolve().parent
    ref = registry()
    require(sha(encode(ref)) == PIN, "plan")
    if len(sys.argv) > 1:
        d = Path(sys.argv[1])
        rows = read((d / "linux/rows.json").read_bytes())
        require(
            summarize(rows, ref) == read((d / "linux/results.json").read_bytes()), "all"
        )
        mac = read((d / "small/rows.json").read_bytes())
        require(
            summarize(mac, {k: v for k, v in ref.items() if k in mac})
            == read((p / "local.json").read_bytes()),
            "subset",
        )
        require(len(mac) == 252, "mac sample")
        for k, z in mac.items():
            for m in ("one", "two"):
                require(
                    all(
                        u == rows[k][m][col]
                        for col, u in z[m].items()
                        if col in ("smv", "hits")
                    ),
                    "platform",
                )
        data = {
            k: {mode + bit: obs["hits"][bit] for mode, obs in r.items() for bit in "01"}
            for k, r in rows.items()
        }
        if "--record" in sys.argv:
            with (p / "observations.json").open("x") as f:
                f.write(
                    "{\n"
                    + ",\n".join(
                        '"'
                        + k
                        + '": '
                        + encode(r).decode().replace("\n", "").replace(" ", "")
                        for k, r in sorted(data.items())
                    )
                    + "\n}\n"
                )
            save(p / "criterion.json", calculate(data))
        require(data == read((p / "observations.json").read_bytes()), "data")
    observed = read((p / "observations.json").read_bytes())
    require(observed == {k: v["expected"] for k, v in ref.items()}, "reference")
    result = calculate(observed)
    require(read((p / "criterion.json").read_bytes()) == result, "summary")
    print(sum(r["counts"]["targets"] for r in result.values()), "logical cells")
    for k, x in result.items():
        print(k, x["classes"], len(x["diff"]))


if __name__ == "__main__":
    check()
