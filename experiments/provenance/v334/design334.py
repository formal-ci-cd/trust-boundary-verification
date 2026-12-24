"""Inputs and independent PC-vector questions. No compiler or solver is invoked here."""

import itertools
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v333")]
from count333 import explicit, pc_count
from scale316 import files, frozen, read, require, sha

VALUES = ("waiting", "s0", "s1", "done")


def graphs():
    for h in range(1, 5):
        yield "free" + str(h), h, []
        if h > 1:
            yield "series" + str(h), h, [(i, i + 1) for i in range(h - 1)]
    yield "fork", 3, [(0, 1), (0, 2)]
    yield "join", 3, [(0, 2), (1, 2)]
    yield "diamond", 4, [(0, 1), (0, 2), (1, 3), (2, 3)]
    yield "two", 4, [(0, 1), (2, 3)]
    yield "reverse", 4, [(i + 1, i) for i in range(3)]
    yield "closure", 4, list(itertools.combinations(range(4), 2))


def generate(h, edges, kind, mode):
    y = files(h + 1, False, kind)
    for i in range(h):
        parents = [f"report{u + 1}" for u, v in edges if v == i]
        name = f"  report{i + 1}:\n".encode()
        require(y["source.yml"].count(name) == 1, "job")
        y["source.yml"] = y["source.yml"].replace(
            name,
            name
            + (
                ("    needs: [" + ", ".join(parents) + "]\n").encode()
                if parents
                else b""
            )
            + (b"    if: false\n" if i == 0 and mode == "skip" else b""),
        )
    if mode == "cancel":
        cfg = read(y["settings.json"])
        cfg["disable_cancel_input"] = False
        y["settings.json"] = frozen(cfg)
    return y


def questions(pc, edges, sender, receiver, mode):
    values = "{" + ", ".join(VALUES) + "}"
    names = [f"pc_j{i}" for i in pc]
    labels = {"outside": " | ".join(f"!({v} in {values})" for v in names)}
    expected = {"outside": mode != "normal"}
    if mode == "normal":
        labels["edge"] = (
            " | ".join(
                f"({names[u]} != done & {names[v]} != waiting)" for u, v in edges
            )
            or "FALSE"
        )
        expected["edge"] = False
        n = len(pc)
        allowed = explicit(n, edges)
        require(len(allowed) == pc_count(n, edges), "independent totals")
        for states in itertools.product(range(4), repeat=n):
            x = " & ".join(
                f"{v} = {VALUES[i]}" for v, i in zip(names, states, strict=True)
            )
            label = "pos" + "".join(map(str, states))
            labels[label] = f"(pc_j{sender} = waiting & pc_j{receiver} = waiting & {x})"
            labels["after" + label] = f"(denied_outcome_saved & {x})"
            expected[label] = states in allowed
    props = {
        k: (
            f"AG !(check334_{k} & EF check334_after{k})"
            if k.startswith("pos")
            else "AG !check334_" + k
        )
        for k in expected
    }
    spec = (
        "DEFINE\n"
        + "".join(f"  check334_{k} := {v};\n" for k, v in labels.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {v};\n" for v in props.values())
    )
    return spec, props, expected


def registry():
    reg = {}
    for graph, h, edges in graphs():
        for kind in ("K", "R"):
            for mode in (
                ("normal", "skip", "cancel") if graph == "series2" else ("normal",)
            ):
                key = f"{graph}-{kind}-{mode}"
                y = generate(h, edges, kind, mode)
                _, _, exp = questions(list(range(1, h + 1)), edges, 0, h + 1, mode)
                reg[key] = {
                    "h": h,
                    "edges": edges,
                    "kind": kind,
                    "mode": mode,
                    "hashes": {n: sha(v) for n, v in y.items()},
                    "predictions": sha(frozen(exp)),
                    "count": len(exp),
                    "yes": sum(exp.values()),
                }
    return reg


if __name__ == "__main__":
    reg = registry()
    print(
        sha(frozen(reg)),
        len(reg),
        sum(r["count"] for r in reg.values()),
        sum(r["yes"] for r in reg.values()),
    )
