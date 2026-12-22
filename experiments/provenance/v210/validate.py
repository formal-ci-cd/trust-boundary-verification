"""Recount concrete paths and ensure deliberately corrupted explanations fail."""

import sys
import zipfile
from collections import Counter
from copy import deepcopy
from pathlib import Path

from paths210 import (
    PIN,
    V,
    complete_log,
    destinations,
    encode,
    frames,
    inspect,
    length,
    read,
    registry,
    require,
    save,
    sequence,
    sha,
)

P = Path(__file__).parent
SELECT = [
    "NRR-success-two1",
    "NRK-success-two1",
    "NKN-failure-two0",
    "NKR-failure-one0",
]


def expected():
    ref = registry()
    require(sha(encode(ref)) == PIN, "plan")
    data = read((V / "v208/bits.json").read_bytes())
    require(data.keys() == ref.keys(), "population")
    targets = {}
    for k, r in ref.items():
        ops = k.split("-")[0]
        for mode, a in r["expected"].items():
            bits = data[k][mode]
            require(
                set(bits) <= set("01")
                and dict(zip(sorted(a), [s == "1" for s in bits], strict=True)) == a,
                "agreement",
            )
            if mode[-1] == "1" and not set(ops) & set("RK"):
                continue
            targets[k + "-" + mode] = destinations(a, len(ops))
    return targets


def verify(k, r, goals):
    ops, _, mode = k.split("-")
    require(
        "unknown" not in r and goals == r["goals"] and set(goals) == r["paths"].keys(),
        "endpoints",
    )
    p = list(r["paths"].values())
    require(
        len({item["prefix"] for item in p}) == len({item["width"] for item in p}) == 1,
        "prefix",
    )
    for g, v in r["paths"].items():
        require(
            v["states"] == length(ops, mode, g) + 1
            and v["checkpoint"] == len(sequence(ops)) + 1,
            "length",
        )
        require(v["steps"][-1][-1] == g or g == "none", "store owner")
    return len(p)


def summarize(rows):
    targets = expected()
    require(targets.keys() == rows.keys(), "membership")
    histogram = Counter()
    modes = {}
    for k, r in rows.items():
        count = verify(k, r, targets[k])
        histogram[str(count)] += 1
        c = modes.setdefault(k.split("-")[-1], Counter())
        c["groups"] += 1
        c["traces"] += count
        c["multiple"] += count > 1
        c["mixed"] += count > 1 and "none" in targets[k]
    return {
        "groups": len(rows),
        "paths": sum(int(k) * n for k, n in histogram.items()),
        "histogram": histogram,
        "modes": modes,
        "examples": {
            k: {f: rows[k][f] for f in ("goals", "probe", "paths")} for k in SELECT
        },
    }


def negatives(inputs, d, rows):
    key = SELECT[0]
    with zipfile.ZipFile(inputs / "NRR-success-two.zip") as src:
        m = read(src.read("pair.smv.map.json"))
    with zipfile.ZipFile(d / (key + ".zip")) as z:
        first = frames(z.read("p1-full.xml"), m, True)
        second = frames(z.read("p2-full.xml"), m, True)
        last = frames(z.read("pnone-full.xml"), m, True)
        log = z.read("p2.log").decode()

    def check(goal, pair):
        return inspect("NRR", "two1", goal, m, pair, first)

    complete_log(log, len(second[0]))
    for g, x in zip(["1", "2", "none"], [first, second, last], strict=True):
        require(check(g, x) == rows[key]["paths"][g], "clean")
    errors = {}

    def reject(tag, f):
        try:
            f()
        except ValueError as e:
            errors[tag] = str(e)
            return
        raise ValueError("accepted " + tag)

    prefix = len(sequence("NRR"))
    changes = [
        ("prefix state", 0, 1, "pc_j2", "done"),
        ("prefix input", 1, prefix - 1, "artifact_delete_j1_s1", "FALSE"),
        ("pending", 0, prefix + 1, "artifact_pending_j1_s1", "FALSE"),
        ("stale after deletion", 0, prefix + 1, "object_0", "TRUE"),
        ("wrong actor", 1, prefix, "actor", "3"),
        ("origin", 0, -2, "object_2_untrusted", "FALSE"),
        ("receipt", 0, -1, "object_receipt_2", "FALSE"),
        ("receiver", 0, -1, "pc_j3", "skipped"),
        ("partial", 1, prefix, "cancel_job", "1"),
    ]
    for tag, t, i, name, value in changes:
        alt = deepcopy(second)
        if alt[t][i][name] == value:
            value = "TRUE" if value == "FALSE" else "FALSE"
        alt[t][i][name] = value
        reject(tag, lambda alt=alt: check("2", alt))
    reject("wrong generation", lambda: check("1", second))
    reject(
        "truncated output",
        lambda: complete_log(
            log.replace("Trace 2 execution completed successfully.", ""), len(second[0])
        ),
    )
    damaged = deepcopy(rows[key])
    del damaged["paths"]["none"]
    reject("missing skipped path", lambda: verify(key, damaged, rows[key]["goals"]))
    return errors


if __name__ == "__main__":
    if len(sys.argv) > 1:
        src, d = map(Path, sys.argv[1:3])
        rows = read((d / "evidence.json").read_bytes())
        data = summarize(rows)
        data["rejected"] = negatives(src, d, rows)
        if "--record" in sys.argv:
            save(P / "results.json", data)
        require(data == read((P / "results.json").read_bytes()), "recount")
    result = read((P / "results.json").read_bytes())
    targets = expected()
    require(
        result["groups"] == len(targets)
        and result["paths"] == sum(map(len, targets.values()))
        and result["histogram"] == Counter(str(len(x)) for x in targets.values()),
        "counts",
    )
    for k in SELECT:
        verify(k, result["examples"][k], targets[k])
    print(
        result["groups"], result["paths"], result["histogram"], len(result["rejected"])
    )
