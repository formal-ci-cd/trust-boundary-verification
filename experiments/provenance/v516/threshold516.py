"""Condition each entry on *which* earlier uploads succeeded, even after their removal."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations_with_replacement, product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v515"))
from order515 import (
    check_layout,
    encode,
    invoke,
    one,
    read,
    require,
    sample,
    sha,
    signature,
    tools,
)
from panel506 import EXACT


def cases(g):
    require(g in ("pilot", "rest"), g)
    k = 2 if g == "pilot" else 3
    return {
        "".join(map(str, edges)) + ("-always" if fixed else "-free"): (edges, fixed)
        for edges, fixed in product(
            combinations_with_replacement(range(2**k), k), (False, True)
        )
    }


def inputs(edges, fixed):
    k = len(edges)
    y = sample(k, "split")
    s = y["source.yml"].decode()
    for i, edge in enumerate(edges, 1):
        pre = f"  c{i}:\n    needs: [a"
        old = pre + f", b{i}]"
        require(s.count(old) == 1, old)
        s = s.replace(
            old, pre + "".join(f", b{j + 1}" for j in range(k) if edge >> j & 1) + "]"
        )
    y["source.yml"] = s.encode()
    y["settings.json"] = encode(
        {**read(y["settings.json"]), "assume_overwrite_delete": fixed}
    )
    return y


def outcomes(edges, fixed, s, p):
    k = len(edges)
    n = k - p - s.bit_count()
    if n < 0 or s and not p:
        return set()
    enabled = any(e & s == e for e in edges)
    return {
        (4 if fixed else 5) if u or enabled else 1 for u in (range(n + 1) if s else [n])
    }


def names(k):
    for s, p, m in product(range(1 << k), range(k + 1), range(8)):
        yield f"joint_{s}_{p}_{m}", s, p, m


def plain(m):
    return "no_delivery_object_0_saved_entry_" + EXACT[m]


def expected(edges, fixed):
    q = {name: m in outcomes(edges, fixed, s, p) for name, s, p, m in names(len(edges))}
    for m in range(8):
        q[plain(m)] = any(
            v
            for n, v in q.items()
            if n.startswith("joint_") and n.endswith("_" + str(m))
        )
    return q


def pack(q):
    require(all(type(x) is bool for x in q.values()), "bits")
    return "".join(str(int(q[n])) for n in sorted(q))


def registration():
    return {
        "tools": tools(),
        "plan": sha((D / "plan.md").read_bytes()),
        "groups": {
            g: {
                n: [signature(inputs(*args)), pack(expected(*args))]
                for n, args in cases(g).items()
            }
            for g in ("pilot", "rest")
        },
    }


def probes(raw, m, edges):
    k = len(edges)
    jobs = m["ir"]["jobs"]
    require(
        [j["id"] for j in jobs[: 2 * k + 1]]
        == ["a"] + [f"{t}{i + 1}" for t in "bc" for i in range(k)],
        "ids",
    )
    for j, e in zip(jobs[k + 1 : 2 * k + 1], edges, strict=True):
        require(
            set(j["needs"]) == {"a"} | {f"b{i + 1}" for i in range(k) if e >> i & 1},
            j["needs"],
        )
    require(
        [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    defs = ["DEFINE"]
    total = []
    for i in range(k):
        var = f"outcome_j{i + 1}_s1"
        pending = f"artifact_pending_j{i + 1}_s1"
        require(var in m["variables"] and pending in m["variables"], var)
        defs.append(f"  earlier_{i} := {var} = v73756363657373;")
        total.append(f"(case {pending} : 1; TRUE : 0; esac)")
    defs.append("  pending_b := " + " + ".join(total) + ";")
    for s in range(1 << k):
        defs.append(
            f"  history_{s} := "
            + " & ".join(("" if s >> i & 1 else "!") + f"earlier_{i}" for i in range(k))
            + ";"
        )
    q = {plain(i): m["properties"][plain(i)] for i in range(8)}
    saved = "delivery_object_0_saved"
    for name, s, p, mask in names(k):
        body = f"(({saved} & history_{s}) & pending_b = {p})"
        for i, kind in enumerate(("gain", "plain", "missing")):
            term = f"EF delivery_object_0_{kind}"
            if not mask >> i & 1:
                term = f"!({term})"
            body = f"({body} & {term})"
        q[name] = f"AG !(!{saved} & EX {body})"
    core = b"".join(
        line
        for line in raw.splitlines(keepends=True)
        if not line.startswith(b"CTLSPEC NAME ")
    )
    require(b"CTLSPEC" not in core and b"pending_b" not in core, "core")
    return core + (
        "\n"
        + "\n".join(defs + [f"CTLSPEC NAME {n} := {e};" for n, e in q.items()])
        + "\n"
    ).encode(), q


def measure(root, b, name, args, audit, verify=one, **options):
    d = root / name
    if not audit:
        d.mkdir()

    def bind(file, data):
        if not audit:
            (d / file).write_bytes(data)
        require((d / file).read_bytes() == data, file)

    y = inputs(*args)
    for n, v in y.items():
        bind(n, v)
    build = invoke(
        d,
        "compile",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--no-job-limit",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
        audit,
    )
    require(not build["exit"], name)
    raw = (d / "pair.smv").read_bytes()
    m = read((d / "pair.smv.map.json").read_bytes())
    probe, props = probes(raw, m, args[0])
    require(props.keys() == expected(*args).keys(), name)
    mapping = encode({**m, "properties": props, "primary_property": plain(1)})
    bind("probe.smv", probe)
    bind("probe.smv.map.json", mapping)
    meta = {
        "model": sha(probe),
        "mapping": sha(mapping),
        "raw": sha(raw),
        "inputs": signature(y),
        "build_ms": build["elapsed_ms"],
    }
    r = verify(d, b, "dependency", meta, props, audit, **options)
    if "positive" in r:
        r["positive"] = pack(r["positive"])
    return {**meta, **r}


def check(g, doc):
    reg = read((D / "expected.json").read_bytes())
    require(
        reg == registration()
        and doc["tools"] == tools()
        and doc["rows"].keys() == cases(g).keys(),
        g,
    )
    count = Counter()
    for n, r in doc["rows"].items():
        digest, q = reg["groups"][g][n]
        require(
            digest == r["inputs"]
            and r["rss_bytes"] > 0
            and r["elapsed_ms"] > 0
            and all(
                len(bytes.fromhex(r[i])) == 32
                for i in ("model", "mapping", "raw", "solver", "log")
            ),
            n,
        )
        check_layout(r, "layout")
        if "unknown" in r:
            require("positive" not in r and (r["exit"] or r["timeout"]), n)
            count["unknown"] += 1
            continue
        a = r["positive"]
        require(
            not r["exit"]
            and not r["timeout"]
            and len(a) == len(q)
            and set(a) <= {"0", "1"},
            n,
        )
        count.update(
            complete=1,
            answers=len(a),
            positive=a.count("1"),
            different=sum(x != y for x, y in zip(a, q, strict=True)),
        )
    print(g, count, flush=True)
    return count


def run(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == tools()
        and registration() == read((D / "expected.json").read_bytes()),
        "tools/plan",
    )
    if g == "rest":
        c = check("pilot", read((work / "pilot/results.json").read_bytes()))
        require(c["complete"] == 20 and not c["different"], "pilot")
    d = work / g
    if not audit:
        d.mkdir()
    rows = cases(g)
    with ThreadPoolExecutor(8) as pool:
        out = dict(
            zip(
                rows,
                pool.map(lambda n: measure(d, b, n, rows[n], audit), rows),
                strict=True,
            )
        )
    doc = {"tools": tools(), "rows": out}
    path = d / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(doc))
    require(read(path.read_bytes()) == doc, "audit")
    counts = check(g, doc)
    require(
        counts["complete"] == len(rows)
        and not counts["unknown"]
        and not counts["different"],
        g,
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json").open("xb") as f:
            f.write(encode(registration()))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            counts = check(g, read((D / (g + ".json")).read_bytes()))
            require(not counts["different"] and not counts["unknown"], g)
    else:
        w, b, g, *extra = sys.argv[1:]
        require(extra in ([], ["--audit"]), "args")
        run(Path(w), Path(b).resolve(), g, bool(extra))
