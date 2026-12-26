"""Check auxiliary-only name conflicts. The report always has a single producer."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from side499 import D, V, answers, build, cases, encode, ident, registry, sha

sys.path.insert(0, str(V / "v494"))
from trial494 import TOOLS, read, require, run_process

PIN = "8db5d0c4dfc922fe29cc8237a14b7c3d1074a84314e961d60904611ef0ea3f02"


def registration():
    raw = (D / "expected.json.gz").read_bytes()
    reg = registry()
    require(sha(raw) == PIN and gzip.decompress(raw) == encode(reg), "forecast")
    return reg["rows"]


def one(root, b, args, audit):
    name = ident(*args)
    work = root / name
    y = build(*args)
    if not audit:
        work.mkdir()
        for k, v in y.items():
            (work / k).write_bytes(v)
    require(all((work / k).read_bytes() == v for k, v in y.items()), name)
    row = {"source": sha(encode({k: sha(v) for k, v in y.items()}))}

    def invoke(label, cmd, bound=None):
        path = work / (label + ".json")
        log = work / (label + ".log")
        if not audit:
            with path.open("xb") as out:
                out.write(encode([cmd, run_process(cmd, work, log, limit=bound)]))
        args_used, obs = read(path.read_bytes())
        require(args_used == cmd and sha(log.read_bytes()) == obs["log"], name)
        row[label] = obs["log"]
        if obs["timeout"] or obs["exit"]:
            row["unknown"] = label + "-timeout" if obs["timeout"] else label + "-exit"
            return False
        return True

    if not invoke(
        "build",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
    ):
        return name, row
    meta = (work / "pair.smv.map.json").read_bytes()
    m = read(meta)
    row.update(model=sha((work / "pair.smv").read_bytes()), mapping=sha(meta))
    require(
        [(o["name"], o["job"], o["step"]) for o in m["objects"]]
        == [("side", 0, 1), ("side", 1, 1), ("side", 2, 1), ("report", 3, 1)],
        name,
    )
    require(
        [(r["job"], r["step"], r["object"]) for r in m["object_receipts"]]
        == [(4, 0, "object_3"), (5, 0, "object_3")],
        name,
    )
    require(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        (name, m["ir"]["diagnostics"]),
    )
    if not invoke(
        "call",
        [
            str(b),
            "verify",
            "pair.smv",
            "--answers-only",
            "--job-order",
            "--monolithic",
            "--log",
            "solver.log",
            "--timeout",
            "180",
        ],
        210,
    ):
        return name, row
    data = read((work / "call.log").read_bytes())
    solver = (work / "solver.log").read_bytes()
    require(
        b"No deadlock state exists" in solver
        and data["initial_states_nonempty"]
        is data["ctl_initial_states_nonempty"]
        is data["answers_only"]
        is True
        and not data["witnesses"]
        and data["status"] == "completed-with-unknown-coverage",
        name,
    )
    by_expr = {q["expression"]: q["value"] for q in data["properties"]}
    props = m["properties"]
    require(
        len(data["properties"]) == len(props) == len(by_expr)
        and set(by_expr) == set(props.values())
        and all(type(x) is bool for x in by_expr.values()),
        name,
    )
    queries = sorted(answers("S", "u"))
    require(sum(z.startswith("no_delivery_") for z in props) == 32, name)
    row.update(
        solver=sha(solver),
        questions=len(props),
        positive="".join(str(int(not by_expr[props[n]])) for n in queries),
    )
    return name, row


def audit(g, doc):
    expected = registration()
    require(
        doc["tools"] == TOOLS
        and doc["pin"] == PIN
        and doc["rows"].keys() == {ident(*a) for a in cases(g)},
        g,
    )
    tally = Counter()
    for p, t, s in cases(g):
        k = ident(p, t, s)
        r = doc["rows"][k]
        group, h, ends, ref = expected[k]
        require(group == g and r["source"] == h, k)
        if "unknown" in r:
            require("positive" not in r, k)
            tally["unknown"] += 1
            continue
        q = answers(ends, t)
        observed = {n: b == "0" for n, b in zip(sorted(q), r["positive"], strict=True)}
        require(
            len(observed) == 35
            and set(r["positive"]) <= set("01")
            and r["questions"] >= 35
            and all(
                len(bytes.fromhex(r[f])) == 32
                for f in ("build", "model", "mapping", "solver", "call")
            ),
            k,
        )
        tally.update(
            complete=1,
            questions=r["questions"],
            compared=35,
            different=sum(v != q[n] for n, v in observed.items()),
        )
        require(sha(encode(q)) == ref, k)
    print(g, dict(tally), flush=True)
    return tally


def load(p):
    return read(gzip.decompress(p.read_bytes()))


def execute(work, b, g, repeat):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS and registration(), "input")
    if g == "rest":
        prior = audit("pilot", load(work / "pilot.json.gz"))
        require(prior["complete"] == 6 and not prior["different"], "pilot")
    stage = work / g
    if not repeat:
        stage.mkdir()
    with ThreadPoolExecutor(6) as pool:
        rows = dict(pool.map(lambda a: one(stage, b, a, repeat), cases(g)))
    doc = {"tools": tools(), "pin": PIN, "rows": rows}
    path = work / (g + ".json.gz")
    if not repeat:
        with path.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(load(path) == doc, g)
    audit(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            audit(g, load(D / (g + ".json.gz")))
    else:
        work, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flag")
        execute(Path(work), Path(b).resolve(), g, bool(flags))
