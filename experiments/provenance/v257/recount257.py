"""Reconcile state predicates and compare only paired completed measurements."""

import sys
from pathlib import Path
from statistics import median

from ending257 import PIN, PROPS, design, encode, read, require, sha

P = Path(__file__).parent


def main(path):
    d = read(path.read_bytes())
    rows = d["rows"]
    ref = design()
    source = read((P.parent / "v250/results.json").read_bytes())
    require(
        ref.keys() == rows.keys() == source.keys()
        and sha(encode(ref)) == PIN == d["meta"]["pin"],
        "inputs",
    )
    measures = {"aggregate": [], "branch": []}
    for k, r in rows.items():
        p = r["proof"]
        a = r["answers"]
        require(
            p["proved"] is True
            and p["source"] == source[k]["model"]
            and p["exit"] == 0
            and not p["timeout"],
            k,
        )
        require(
            set(a)
            == {
                "early",
                "branch_original",
                "branch_reduced",
                "aggregate_original",
                "aggregate_reduced",
            },
            k,
        )
        for label, o in a.items():
            key = label.split("_")[0]
            expected = True if key == "early" else ref[k]["expected"][key]
            require(
                o["answer"] is expected and o["exit"] == 0 and not o["timeout"],
                (k, label),
            )
            require(
                o["args"] == ["NuSMV", "-dynamic", "-dcx", "-coi", label + ".smv"], k
            )
            if key == "early":
                require(
                    o["expression"]
                    == "AG !(denied_artifact_restored & !denied_outcome_end)",
                    k,
                )
                continue
            require(key in PROPS and source[k]["checks"][key]["answer"] is expected, k)
        for key, entries in measures.items():
            u, v = [a[key + "_" + tag] for tag in ("original", "reduced")]
            prefix = "pr" if key == "aggregate" else "denied"
            expr = u["expression"]
            for tag in ("yes", "no"):
                name = f"{prefix}_outcome_{tag}"
                require(expr.count(name) == 1, k)
                expr = expr.replace(name, "v257_" + name)
            require(expr == v["expression"], k)
            x = u["elapsed_ms"] / 1000
            y = (v["elapsed_ms"] + p["elapsed_ms"]) / 1000
            entries.append((x, y))
            if k.startswith("30-wide"):
                print(k, key, round(x, 2), round(y, 2), round(x / y, 2))
    print(
        "proofs",
        len(rows),
        "early witnesses",
        sum(r["answers"]["early"]["answer"] for r in rows.values()),
    )
    for tag, samples in measures.items():
        print(
            tag,
            "faster",
            sum(y < x for x, y in samples),
            "median original",
            round(median(x for x, y in samples), 2),
            "median reduced",
            round(median(y for x, y in samples), 2),
            "median ratio",
            round(median(x / y for x, y in samples), 2),
        )


if __name__ == "__main__":
    main(P / "results.json" if len(sys.argv) == 1 else Path(sys.argv[1]))
