"""Compare the actual data-only reduction with full-model answers and COI."""

import sys
from collections import Counter
from pathlib import Path

from test211 import PIN, encode, generate, plan, read, require, save, sha

P = Path(__file__).parent


def compare(rows):
    ref = plan()
    require(sha(encode(ref)) == PIN, "registry")
    require(rows.keys() == set(ref) | {"base-" + k[5:] for k in ref}, "all models")
    c = Counter()
    missed = []
    added = []
    same_target = []
    changed = []
    split = []
    for k, r in sorted(rows.items()):
        baseline = k.startswith("base")
        require(set(r) == ({"free"} if baseline else {"free", "ab", "ba"}), "missing")
        for order, obs in r.items():
            x = obs["answers"]
            require(
                x == obs["coi"] and all(type(v) is bool for v in x.values()),
                "reduction",
            )
            c["models"] += 1
            c["formulas"] += len(x)
            c["traces"] += int(x["received"])
            if baseline:
                _, gate, write = k.split("-")
                require(
                    x
                    == {
                        "fails": False,
                        "passes": True,
                        "stored": True,
                        "received": gate != "failure",
                        "write": gate != "failure" and write == "1",
                        "skipped": gate == "failure",
                        "wrong_origin": False,
                    },
                    "baseline",
                )
                continue
            require(x == ref[k]["expected"][order], k)
            require(
                x["stored"]
                and x["retained"]
                and not x["loss"]
                and not x["wrong_origin"],
                "identity",
            )
            if x["received"]:
                require(obs["paths"]["hit"][1] == "object_0", "target")
            if x["mixed"]:
                require(
                    {obs["paths"]["through"], obs["paths"]["without"]} == {"ab", "ba"},
                    "orders",
                )
        if baseline:
            continue
        a = r["free"]["answers"]
        b = rows["base-" + k[5:]]["free"]["answers"]
        require(
            a["received"]
            == (r["ab"]["answers"]["received"] or r["ba"]["answers"]["received"]),
            "order union",
        )
        c["inputs"] += 1
        c["reach"] += a["received"]
        c["write"] += a["write"]
        c["mixed"] += a["mixed"]
        c["late"] += a["decided"]
        c["both_orders_hit"] += all(r[o]["answers"]["received"] for o in ("ab", "ba"))
        if a["received"] and not b["received"]:
            missed.append(k)
        if b["received"] and not a["received"]:
            added.append(k)
        if k[3] == "0":
            require(all(a[n] == v for n, v in b.items()), "disjoint baseline")
            continue
        peer = k[:3] + "0" + k[4:]
        files, control = (generate(*ref[q]["args"]) for q in [k, peer])
        require(
            files["reader.yml"] == control["reader.yml"]
            and files["settings.json"] == control["settings.json"],
            "same receiver",
        )
        require(
            [
                (x, y)
                for x, y in zip(
                    files["source.yml"].splitlines(),
                    control["source.yml"].splitlines(),
                    strict=True,
                )
                if x != y
            ]
            == [(b"          name: report-a", b"          name: report-b")],
            "single line",
        )
        ctrl = rows[peer]["free"]["answers"]
        c["one_line"] += 1
        c["write_changes"] += ctrl["write"] != a["write"]
        if ctrl["received"] != a["received"]:
            changed.append([peer, k])
        if ctrl["mixed"] != a["mixed"]:
            split.append([peer, k])
            if ctrl["received"] == a["received"] and ctrl["write"] == a["write"]:
                same_target.append([peer, k])
    return {
        "counts": c,
        "missed_by_data_only": missed,
        "extra_by_data_only": added,
        "receipt_change": changed,
        "branch_change": split,
        "same_P2_and_write": same_target,
    }


def portable(raw):
    return {
        k: {o: {n: v for n, v in r.items() if n != "probe"} for o, r in row.items()}
        for k, row in raw.items()
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        obs = portable(read((Path(sys.argv[1]) / "rows.json").read_bytes()))
        report = compare(obs)
        if "--record" in sys.argv:
            save(P / "observations.json", obs)
            save(P / "results.json", report)
        require(read((P / "observations.json").read_bytes()) == obs, "archive")
    report = compare(read((P / "observations.json").read_bytes()))
    require(read((P / "results.json").read_bytes()) == report, "summary")
    print(report["counts"])
    for k, r in report.items():
        if k != "counts":
            print(k, len(r), r[:2])
