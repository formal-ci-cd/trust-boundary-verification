"""One-state controls for a reporting boundary. The number of state bits is varied."""

import itertools
import re
import resource
import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v316"))
from scale316 import dump, read, require, run_process, sha

SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
SIZES = (1000, 1022, 1023, 1024, 1025, 1165)
KINDS = ("VAR", "FROZENVAR", "IVAR")


def generate(n, kind):
    names = [f"bit_{i}" for i in range(n)]
    states = names if kind != "IVAR" else names[:1]
    model = ["MODULE main", "VAR", "  bit_0 : boolean;", kind]
    model.extend(f"  {s} : boolean;" for s in names[1:])
    model.extend(["DEFINE", "  any_high := " + " | ".join(states) + ";", "ASSIGN"])
    for name in states:
        model.append(f"  init({name}) := FALSE;")
        if kind == "VAR" or name == "bit_0":
            model.append(f"  next({name}) := FALSE;")
    model.extend(["CTLSPEC FALSE;", "CTLSPEC AG !any_high;"])
    return ("\n".join(model) + "\n").encode(), names


def trial(p, size, kind, audit):
    body, names = generate(size, kind)
    cmd = ["NuSMV", "-ctt", "-dcx", "-r", "-i", "order.txt", "trial.smv"]
    setup = ["NuSMV", "-int"]
    query = b"read_model -i trial.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o order.txt\nquit -x\n"
    if not audit:
        p.mkdir()
        (p / "trial.smv").write_bytes(body)
        (p / "order.cmd").write_bytes(query)
        dump(
            p / "prep.json",
            {
                "cmd": setup,
                **run_process(setup, p, p / "order.log", p / "order.cmd", limit=40),
            },
        )
        dump(
            p / "meta.json",
            {"cmd": cmd, **run_process(cmd, p, p / "solver.log", limit=900)},
        )
    info = read((p / "prep.json").read_bytes())
    require(
        info["cmd"] == setup
        and info["exit"] == 0
        and not info["timeout"]
        and (p / "order.cmd").read_bytes() == query
        and info["log"] == sha((p / "order.log").read_bytes()),
        "preparation",
    )
    rec = read((p / "meta.json").read_bytes())
    raw = (p / "solver.log").read_bytes()
    require(
        rec["log"] == sha(raw)
        and rec["cmd"] == cmd
        and not rec["timeout"]
        and rec["exit"] == 0,
        "process",
    )
    require(
        (p / "trial.smv").read_bytes() == body
        and sorted((p / "order.txt").read_text().split()) == sorted(names),
        "bits",
    )
    require(
        b"No deadlock state exists" in raw
        and not re.search(rb"\b(error|undefined|fatal)\b", raw, re.IGNORECASE),
        "domain",
    )
    pairs = re.findall(rb"^-- specification (.*?)\s+is (true|false)", raw, re.MULTILINE)
    require(pairs == [(b"FALSE", b"false"), (b"AG !any_high", b"true")], pairs)
    [matches] = re.findall(rb"reachable states: (\S+) .*? out of (\S+) ", raw)
    return {
        "model": sha(body),
        "order": sha((p / "order.txt").read_bytes()),
        "log": sha(raw),
        "states": matches[0].decode(),
        "domain": matches[1].decode(),
    }


def check(data):
    rows = data["rows"]
    require(
        data["solver"] == SOLVER and len(rows) == len(SIZES) * len(KINDS), "inventory"
    )
    for kind, size in itertools.product(KINDS, SIZES):
        r = rows[f"{kind}-{size}"]
        need_inf = size >= 1024 and kind != "IVAR"
        require(r["model"] == sha(generate(size, kind)[0]), "source")
        print(kind, size, r["states"], r["domain"])
        require(r["states"] == ("inf" if need_inf else "1"), "hypothesis")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        d = Path(sys.argv[1]).resolve()
        b = Path(shutil.which("NuSMV"))
        require(sha(b.read_bytes()) == SOLVER, "solver")
        audit = "--audit" in sys.argv
        if not audit:
            d.mkdir()
        data = {
            "solver": SOLVER,
            "rows": {
                f"{k}-{n}": trial(d / f"{k}-{n}", n, k, audit)
                for k, n in itertools.product(KINDS, SIZES)
            },
        }
        require(sha(b.read_bytes()) == SOLVER, "solver")
        if not audit:
            dump(d / "results.json", data)
        require(read((d / "results.json").read_bytes()) == data, "replay")
        check(data)
