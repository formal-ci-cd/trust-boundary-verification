"""Reconcile all bindings and measure errors from coarser controls."""

from collections import Counter
from pathlib import Path

from routes247 import COLS, PIN, encode, read, registry, require, sha

P = Path(__file__).parent


def bits(a):
    require(len(a) == len(COLS) and all(type(v) is bool for v in a), "decision list")
    return "".join(str(int(v)) for v in a)


def pack(raw):
    require(raw["design"] == PIN, "plan")
    with (P / "answers.jsonl").open("x") as f:
        import json

        print(json.dumps(raw["meta"], sort_keys=True), file=f)
        for k, r in sorted(raw["rows"].items()):
            if "unknown" in r:
                raise ValueError((k, r["unknown"]))
            require(
                len({h for o, t, h in r["bindings"]}) == len(r["answers"]), "routes"
            )
            line = [
                k,
                r["model"],
                bits(r["aggregate"]),
                [bits(v) for v in r["answers"]],
                sha(encode(r)),
            ]
            print(json.dumps(line, separators=(",", ":")), file=f)


def data():
    first, *lines = (P / "answers.jsonl").read_bytes().splitlines()
    rows = {}

    def decode(b):
        require(set(b) <= {"1", "0"} and len(b) == len(COLS), "fields")
        return dict(zip(COLS, [v == "1" for v in b], strict=True))

    for line in lines:
        k, h, g, rs, digest = read(line)
        require(k not in rows and len(h) == len(digest) == 64, "ID")
        rows[k] = (h, decode(g), [decode(r) for r in rs], digest)
    return read(first), rows


def score(original=None):
    ref = registry()
    meta, rows = data()
    require(sha(encode(ref)) == PIN and rows.keys() == ref.keys(), "design drift")
    if original:
        require(
            original["design"] == PIN
            and meta == original["meta"]
            and original["rows"].keys() == rows.keys(),
            "raw",
        )
    counts = {}
    for k, (h, g, a, digest) in rows.items():
        if original:
            actual = original["rows"][k]
            require(
                digest == sha(encode(actual))
                and h == actual["model"]
                and list(g.values()) == actual["aggregate"]
                and [list(r.values()) for r in a] == actual["answers"],
                "raw observation",
            )
        group = k[0]
        if group != "C" and k.endswith("b"):
            require(rows[k[:-1] + "a"][1:3] == (g, a), "job ordering")
        if group != "C" and k.endswith("b"):
            group += "-reversed"
        c = counts.setdefault(group, Counter())
        c["inputs"] += 1
        c["any_receipt"] += g["restore"]
        c["any_fork"] += g["c_fork"]
        c["any_write"] += g["write"]
        bindings = [q for q, e in ref[k]["routes"]]
        for t in ["available", "restore", "write"]:
            require(g[t] == any(r[t] for r in a), "aggregate")
        for (q, expected), r in zip(ref[k]["routes"], a, strict=True):
            require(list(r.values()) == expected, k)
            dst = q["to_job"]
            c["policies"] += 1
            c["reached_" + dst] += r["restore"]
            c["fork_" + dst] += r["c_fork"]
            c.update(r)
            recipient = any(
                u["restore"]
                for binding, u in zip(bindings, a, strict=True)
                if binding["to_job"] == dst
            )
            for tag, signal, target in [
                ("any", g["restore"], r["restore"]),
                ("privileged", g["write"], r["restore"]),
                ("separate", r["available"] and recipient, r["restore"]),
                ("global_fork", g["c_fork"], r["c_fork"]),
                ("separate_fork", r["c_yes"] and r["c_no"], r["c_fork"]),
            ]:
                c[tag + "_fp"] += signal and not target
                c[tag + "_fn"] += target and not signal
    return counts


if __name__ == "__main__":
    import sys

    from panel import dump

    if "--record" in sys.argv:
        raw = read(Path(sys.argv[1]).read_bytes())
        pack(raw)
        dump(P / "summary.json", score(raw))
    results = score()
    require(results == read((P / "summary.json").read_bytes()), "recount")
    for k, r in sorted(results.items()):
        print(k, {t: v for t, v in r.items() if v})
