"""Count NuSMV state diagrams in disjoint working directories, not solver-reported INF values."""

import json
import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from decision357 import decoder, measure, need, pack

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v316"))
from scale316 import dump, read, run_process, sha

P = "d56206144573dccffdd511884b8b26f12a89b6222bbc2f88cc719394eab1aa36"
TINY = b"""MODULE main
FROZENVAR
 q : {aa,bb,cc};
VAR
 x : {a,b,c,d,e};
 u : boolean;
ASSIGN
 init(x) := a;
 next(x) := case x = a : b; TRUE : c; esac;
 init(u) := FALSE;
 next(u) := !u;
CTLSPEC FALSE;
"""
NAMES = ("Init", "Reachables")


def domain(expr):
    if expr == "boolean":
        return ["FALSE", "TRUE"]
    need(expr.startswith("{") and expr.endswith("}"), expr)
    out = [v.strip() for v in expr[1:-1].split(",")]
    need(
        out and len(set(out)) == len(out) and all(re.fullmatch(r"\w+", v) for v in out),
        expr,
    )
    return out


def data(prev, r):
    if prev is None:
        return (
            TINY,
            b"q.1\nq.0\nx.2\nx.1\nx.0\nu\n",
            {"q": "{aa,bb,cc}", "x": "{a,b,c,d,e}", "u": "boolean"},
        )
    raw = (prev / "pair.smv").read_bytes()
    meta = (prev / "pair.smv.map.json").read_bytes()
    need((sha(raw), sha(meta)) == (r["model"], r["mapping"]), "source")
    core, sep, end = raw.partition(b"CTLSPEC NAME ")
    need(sep and all(l.startswith(sep) for l in (sep + end).splitlines()), "tail")
    order = (
        (prev / "questions" if r["pool"] == "small" else prev) / "byjob.ord"
    ).read_bytes()
    need(r["order"] in (None, sha(order)), "variable order")
    fields = read(meta)["variables"]
    for name in order.decode().splitlines():
        need(name.split(".")[0] in fields, name)
    return (
        core + b"CTLSPEC FALSE;\n",
        order,
        {
            k: v["domain"]
            for k, v in fields.items()
            if v["kind"] in ("VAR", "FROZENVAR")
        },
    )


def trial(d, prev, r, audit, *, enlarged=False):
    if not audit:
        d.mkdir()
    model, order, domain_expr = data(prev, r)
    field = {k: domain(v) for k, v in domain_expr.items()}
    symbols = [v for v in order.decode().splitlines() if v.split(".")[0] in field]
    names = {v.split(".")[0] for v in symbols}
    need(names == {k for k, v in field.items() if len(v) > 1}, "nonconstant fields")
    lines = [
        "read_model -i model.smv",
        "go",
        "check_fsm",
        "compute_reachable",
        "print_reachable_states",
        "write_order -o actual.ord",
        "dump_fsm -o state.dot -i -r",
    ]
    if enlarged:
        lines = [
            'set "BDD.Hard limit for cache size" 4194304',
            'set "BDD.Limit for fast unique table growth" 4194304',
            "set_bdd_parameters -s",
            *lines,
            "print_bdd_stats",
        ]
    outputs = {}
    for name in sorted(names):
        if domain_expr[name] != "boolean":
            outputs[name] = f"m{len(outputs)}.dot"
            lines.append(f'dump_expr -e "{name}" -o {outputs[name]} -f dot')
    script = ("\n".join([*lines, "quit -x"]) + "\n").encode()
    for key, raw in [("model.smv", model), ("same.ord", order), ("script", script)]:
        if not audit:
            (d / key).write_bytes(raw)
        need((d / key).read_bytes() == raw, key)
    cmd = ["NuSMV", "-dcx", *(["-mono"] if enlarged else []), "-i", "same.ord", "-int"]
    if not audit:
        dump(
            d / "call.json",
            {
                "cmd": cmd,
                **run_process(cmd, d, d / "out.log", d / "script", limit=43200),
            },
        )
    obs = read((d / "call.json").read_bytes())
    log = (d / "out.log").read_bytes()
    need(
        obs["cmd"] == cmd
        and obs["log"] == sha(log)
        and not obs["timeout"]
        and obs["exit"] == 0,
        "process",
    )
    need(
        b"No deadlock state exists" in log
        and not re.search(rb"\b(error|undefined|fatal|aborted)\b", log, re.IGNORECASE),
        "check_fsm",
    )
    if enlarged:
        for key in ("Hard limit for cache size", "Limit for fast unique table growth"):
            need(
                sum(
                    line.strip() == key + ": 4194304"
                    for line in log.decode().splitlines()
                )
                == 2,
                key,
            )
    need((d / "actual.ord").read_bytes() == order, "order")
    [display] = re.findall(rb"reachable states: (\S+)", log)
    [diameter] = re.findall(rb"system diameter: (\d+)", log)
    lut = {}
    for name in sorted(names):
        bits = [t for t in symbols if t.split(".")[0] == name]
        text = (d / outputs[name]).read_text() if name in outputs else None
        lut[name] = decoder(name, field[name], text, bits)
    diagram = [symbols, lut, *pack((d / "state.dot").read_text(), symbols, NAMES)]
    count = measure(diagram)
    raw = (json.dumps(diagram, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if not audit:
        (d / "encoded.json").write_bytes(raw)
    need((d / "encoded.json").read_bytes() == raw, "diagram")
    return {
        **count,
        "projection": sha(raw),
        "display": display.decode(),
        "diameter": int(diameter),
        "log": sha(log),
        "model": sha(model),
        "order": sha(order),
        "script": sha(script),
    }


def panel(group):
    forecast = (V / "v341/forecast.json").read_bytes()
    need(sha(forecast) == P, "inputs")
    obj = read(forecast)
    items = obj["rows"]

    def family(k):
        if items[k]["pool"] == "small":
            return "small"
        if k.startswith("10-"):
            return "medium"
        if k.startswith(("31-chain", "40-chain")):
            return "baseline"
        if k.startswith("48-chain"):
            return "target"
        return None

    chosen = (
        {k: v for k, v in items.items() if family(k) == group}
        if group != "toy"
        else {"toy": None}
    )
    need(
        len(chosen)
        == {"toy": 1, "small": 26, "medium": 4, "baseline": 4, "target": 2}[group],
        "plan",
    )
    return chosen, obj["solver"]


def compare(results, group):
    ref, solver = panel(group)
    need(results["rows"].keys() == ref.keys() and results["solver"] == solver, "scope")
    for k, r in results["rows"].items():
        if group == "toy":
            need(
                r["domain"] == "30"
                and r["initial"] == "3"
                and r["reachable"] == "12"
                and r["reachable_bitstrings"] != "12",
                "control",
            )
        else:
            need(
                r["initial"] == "180"
                and r["reachable"] == ref[k]["states"]
                and r["diameter"] == int(ref[k]["diameter"]),
                k,
            )
    print(group, len(ref), "compared", flush=True)


def main(d, small, large, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref, stamp = panel(group)
    b = Path(shutil.which("NuSMV"))
    need(sha(b.read_bytes()) == stamp, "solver")
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(2) as pool:
        tasks = {
            pool.submit(
                trial,
                d / k,
                None if group == "toy" else (small if group == "small" else large) / k,
                v,
                audit,
            ): k
            for k, v in ref.items()
        }
        for t in as_completed(tasks):
            k = tasks[t]
            rows[k] = t.result()
            print(
                k,
                rows[k]["display"],
                rows[k]["reachable"],
                rows[k]["nodes"],
                flush=True,
            )
    need(sha(b.read_bytes()) == stamp, "solver")
    out = {"solver": stamp, "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    need(out == read((d / "results.json").read_bytes()), "replay")
    compare(out, group)


if __name__ == "__main__":
    main(
        *(Path(s).resolve() for s in sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv
    )
