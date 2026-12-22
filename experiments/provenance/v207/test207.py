"""Trial registry uses three head settings for each distinct YAML pair."""

import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from expand import V, dump, expand, frozen, plan, require, sha

sys.path.insert(0, str(V / "v206"))
from compare206 import bind, formulas, read, trial, truth

PIN = "63eda8b35a2942a878e6d7bb73b017a706ed3fea172719838ed2c87952fa2f35"


def queries(m, n):
    names, _ = bind(m, n)
    result = formulas(m, n)
    for label, prop in names.items():
        expr = m["properties"][prop]
        require(result.setdefault(label, expr) == expr, label)
    return result


def run_one(d, b, item, audit):
    key, r = item
    return trial(
        d,
        b,
        (key, {"files": r["sha"], "args": r["args"]}),
        audit,
        generator=expand,
        queries=queries,
    )


def check(ref, rows):
    require(rows.keys() == ref.keys(), "population")
    out = {"mismatch": [], "unknown": {}, "partition": []}
    old = truth()
    for group in ["old", "new"]:
        for head in ["free", "topic", "other"]:
            c = Counter()
            for k, r in rows.items():
                if bool(set(k[:2]) & set("FDL")) != (group == "new") or not k.endswith(
                    "-" + head
                ):
                    continue
                c["n"] += 1
                if "answers" not in r:
                    out["unknown"][k] = r["unknown"]
                    continue
                a = r["answers"]
                c["answers"] += len(a)
                if a != ref[k]["expected"]:
                    out["mismatch"].append(k)
                c["matched"] += a == ref[k]["expected"]
                c["some"] += any(a["get" + str(i)] for i in range(3))
                differences = 0
                if head == "free":
                    controls = [
                        rows[k[:-4] + x].get("answers", {}) for x in ["topic", "other"]
                    ]
                    require(all(controls), "head controls")
                    if any(
                        v != any(b[name] for b in controls) for name, v in a.items()
                    ):
                        out["partition"].append(k)
                    if group == "old":
                        require(
                            all(a[name] == v for name, v in old[k[:-5]].items()),
                            "prior grid",
                        )
                for i, j in [(0, 1), (0, 2), (1, 2)]:
                    label = f"{i}_{j}"
                    first = a[f"get{i}"] and a[f"get{j}"]
                    second = a["left" + label] and a["right" + label]
                    third = a["pair" + label]
                    require(
                        first >= second >= third and third <= a["at" + label],
                        "implication",
                    )
                    c["pairs"] += 1
                    c["naive"] += first
                    c["checkpoint"] += second
                    c["shared"] += third
                    differences += second != third
                    if head == "free":
                        est = any(
                            b["left" + label] and b["right" + label] for b in controls
                        )
                        c["head_partition_diff"] += est != third
                c["different_input"] += differences > 0
            out[group + "-" + head] = c
    return out


def main(d, b, audit):
    ref = plan()
    require(sha(frozen(ref)) == PIN, "pin")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(lambda row: run_one(d, b, row, audit), ref.items()),
                strict=True,
            )
        )
    summary = check(ref, rows)
    for name, x in [("rows", rows), ("summary", summary)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, x)
        require(read(p.read_bytes()) == x, "recount")
    for k, v in summary.items():
        print(k, v if isinstance(v, Counter) else len(v))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
