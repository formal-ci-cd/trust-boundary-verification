"""Test whether NuSMV printed concrete paths with a common full prefix."""

import sys
from pathlib import Path

from test211 import (
    decode,
    encode,
    formula,
    generate,
    inspect,
    parse,
    plan,
    read,
    require,
    save,
    sha,
)


def extract(d, r):
    require(
        all((d / n).read_bytes() == b for n, b in generate(*r["args"]).items()),
        "source",
    )
    m = read((d / "pair.smv.map.json").read_bytes())
    text, spec = formula(m, (d / "pair.smv").read_text(), "free")
    require(text == (d / "free.smv").read_text(), "SMV")
    log = (d / "free.log").read_text()
    a, obs = inspect(m, log, spec, "free")
    require(a == r["expected"]["free"] and a["mixed"], "branch")
    _, blocks = parse(log, {"properties": spec})
    state_names = {
        k for k, v in m["variables"].items() if v["kind"] in {"VAR", "FROZENVAR"}
    }
    input_names = {k for k, v in m["variables"].items() if v["kind"] == "IVAR"}
    require(state_names | input_names == m["variables"].keys(), "schema")
    paths = {}
    for name in ["through", "without"]:
        states, actions = decode(blocks[name])
        t = next(i for i, x in enumerate(states) if x["aux_ready"] == "TRUE")
        xs = [{k: x[k] for k in sorted(state_names)} for x in states]
        us = [{k: u[k] for k in sorted(input_names)} for u in actions]
        require(
            all(
                s["pc_j0"] == "done"
                and s["object_0"] == s["object_0_untrusted"] == "TRUE"
                for s in xs[t:]
            ),
            "target",
        )
        require(
            xs[t]["pc_j1"] == xs[t]["pc_j2"] == "s1" and xs[t]["pc_j3"] == "waiting",
            "point",
        )
        require(all(s["pc_j3"] == "waiting" for s in xs[: t + 1]), "early receiver")
        order = obs[name]
        i, j = map("ab".index, order)
        winner, loser = i + 1, j + 1
        require(
            xs[-1][f"outcome_j{winner}_s1"] == "v73756363657373"
            and xs[-1][f"outcome_j{loser}_s1"] == "v6661696c757265",
            "collision",
        )
        conclusion = "success" if r["args"][j] == "C" else "failure"
        require(
            xs[-1][f"pc_j{loser}"] == ("done" if conclusion == "success" else "failed"),
            "continuation",
        )
        require((conclusion == r["args"][3]) == (name == "through"), "gate")
        paths[name] = {
            "at": t + 1,
            "prefix": sha(encode([xs[: t + 1], us[:t]])),
            "order": order,
            "conclusion": conclusion,
            "receiver": xs[-1]["pc_j3"],
            "states": len(xs),
        }
    return {
        "state_variables": len(state_names),
        "input_variables": len(input_names),
        "matched": paths["through"]["prefix"] == paths["without"]["prefix"],
        "paths": paths,
    }


if __name__ == "__main__":
    p = Path(__file__).with_name("prefix.json")
    if len(sys.argv) > 1:
        d = Path(sys.argv[1])
        data = {
            k: extract(d / k, r)
            for k, r in plan().items()
            if r["expected"]["free"]["mixed"]
        }
        if "--record" in sys.argv:
            save(p, data)
        require(data == read(p.read_bytes()), "recount")
    rows = read(p.read_bytes())
    print(len(rows), sum(r["matched"] for r in rows.values()))
