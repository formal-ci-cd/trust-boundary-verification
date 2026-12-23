"""Require all planned inputs and check direct traces condition by condition."""

import sys
from collections import Counter
from pathlib import Path

from observe import cases, count, read, require, save, sha

P = Path(__file__).parent


def summarize(rows):
    out = count(rows)
    support = {k: Counter() for k in out}
    for k, inputs, expected, mode in cases():
        obs = rows[k]
        require(
            obs["inputs"] == {n: sha(b) for n, b in inputs.items()}, "input binding"
        )
        if "unknown" in obs:
            continue
        a = obs["answers"]
        c = support[mode]
        codes = obs["diagnostics"]
        if codes == ["cache-inventory-closed"]:
            c["no_extra_diagnostic"] += 1
        else:
            c["other_diagnostic"] += 1
        require(
            set(obs["witnesses"]) == {x for x in ("restore", "write") if a[x]},
            "missing",
        )
        for tag, r in obs["witnesses"].items():
            require(
                1 < r["before"] < r["receipt"] and r["selected"] >= 1, "event order"
            )
            require(
                r["member"] == ("x.txt" if mode == "independent" else "note.txt"),
                "source",
            )
            require(list(r["destination_flags"].values()) == ["TRUE"], "restore region")
            require((r["contents"] == "write") == expected["write"], "contents")
            if tag == "restore":
                c["selected_" + str(r["selected"])] += 1
        if mode == "default":
            for change in ("cancel", "optional"):
                alt = rows[k.removesuffix("default") + change]
                if change == "cancel":
                    require(alt["model"] == obs["model"], "changed SMV")
                if "unknown" not in alt:
                    require(
                        all(
                            a[x] == alt["answers"][x]
                            for x in ["save", "restore", "write"]
                        ),
                        "P1/P2 movement",
                    )
    return {k: {**v, "support": support[k]} for k, v in out.items()}


def pack(rows):
    return {
        k: {
            x: y
            for x, y in r.items()
            if x not in ("build", "ctl", "expected", "inputs")
        }
        for k, r in rows.items()
    }


def unpack(d):
    return {
        k: {**d[k], "expected": e, "inputs": {n: sha(b) for n, b in f.items()}}
        for k, f, e, _ in cases()
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        data = read((root / "rows.json").read_bytes())
        require(
            read((root / "results.json").read_bytes()) == count(data), "remote recount"
        )
        doc = pack(data)
        require(summarize(data) == summarize(unpack(doc)), "projection")
        if "--record" in sys.argv:
            save(P / "answers.json", doc)
            save(P / "results.json", summarize(data))
        saved = read((P / "answers.json").read_bytes())
        require(saved.keys() == doc.keys(), "rows")
        for k, r in doc.items():
            require(
                all(
                    saved[k][n] == r[n]
                    for n in ("answers", "diagnostics", "probe", "model")
                ),
                "changed answers",
            )
    archive = read((P / "answers.json").read_bytes())
    require(len(archive) == 164, "size")
    report = summarize(unpack(archive))
    require(report == read((P / "results.json").read_bytes()), "summary")
    for group, r in report.items():
        print(group, r["counts"]["matched"], r["support"])
