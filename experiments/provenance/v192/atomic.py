"""Contrast atomic and two-phase overwrites in an inert, single-slot store."""

import itertools
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v157"), str(V / "v191")]
from orders import material, vectors
from series import dump, frozen, require, sha


def enumerate_paths(v, split, fixed):
    order, gate, oa, ob, ca, cb, _w = v
    ops = {
        j: (
            ["del" + j, "put" + j]
            if over and split
            else ["replace" + j]
            if over
            else ["put" + j]
        )
        for j, over in zip("ab", [oa, ob], strict=True)
    }
    paths = {}
    for schedule in itertools.permutations(ops["a"] + ops["b"]):
        if any([x for x in schedule if x[-1] == j] != ops[j] for j in "ab"):
            continue
        if order != "free" and list(schedule) != ops[order[0]] + ops[order[1]]:
            continue
        for da, db in itertools.product([True] if fixed else [True, False], repeat=2):
            current = None
            failure = False
            for action in schedule:
                who = action[-1]
                if not action.startswith("put") and {"a": da, "b": db}[who]:
                    current = None
                if not action.startswith("del"):
                    if current is None:
                        current = who
                    elif not {"a": ca, "b": cb}[who]:
                        failure = True
            if gate == "all" or failure == (gate == "failure"):
                paths.setdefault(current, [list(schedule), da, db])
    return paths


def fixtures(v):
    f = material(v)
    settings = json.loads(f["settings.json"])
    settings["require_artifact_selection"] = True
    f["settings.json"] = frozen(settings)
    return f


def plan():
    out = {}
    for i, v in enumerate(vectors()):
        f = fixtures(v)
        out[f"t{i:03d}"] = {
            "inputs": {k: sha(b) for k, b in f.items()},
            "args": list(v),
            "paths": {
                mode + str(int(fixed)): enumerate_paths(v, split, fixed)
                for mode, split in [("atomic", False), ("split", True)]
                for fixed in [False, True]
            },
        }
    require(len(out) == 288, "size")
    return out


def micro(v, split, fixed):
    order, gate, oa, ob, ca, cb, _w = v
    lines = [
        "MODULE main",
        "IVAR",
        "  actor : {idle, ja, jb};",
        "  delete_ok : boolean;",
        "VAR",
        "  slot : {empty, va, vb};",
        "  phase_a : {begin_op, create_op, finished};",
        "  phase_b : {begin_op, create_op, finished};",
        "  failed : boolean;",
        "DEFINE",
    ]
    for j, over, keep in [("a", oa, ca), ("b", ob, cb)]:
        other = {"a": "b", "b": "a"}[j]
        guard = f"phase_{other} = finished" if order == other + j else "TRUE"
        action = f"(actor = j{j} & {guard})"
        begin = f"({action} & phase_{j} = begin_op)"
        delete = f"({begin} & {'TRUE' if fixed else 'delete_ok'})" if over else "FALSE"
        put = f"({action} & phase_{j} = create_op)" if over and split else begin
        lines.extend(
            [
                f"  drop_{j} := {delete};",
                f"  put_{j} := {put};",
                f"  conflict_{j} := put_{j} & slot != empty & !drop_{j};",
                f"  abort_{j} := conflict_{j} & {str(not keep).upper()};",
            ]
        )
    trigger = {"all": "TRUE", "success": "!failed", "failure": "failed"}[gate]
    lines.extend(
        [
            f"  receive := phase_a = finished & phase_b = finished & {trigger};",
            "  got_a := receive & slot = va;",
            "  got_b := receive & slot = vb;",
            "ASSIGN",
            "  init(slot) := empty;",
            "  init(failed) := FALSE;",
            "  next(failed) := failed | abort_a | abort_b;",
            "  next(slot) := case put_a & !conflict_a : va; put_b & !conflict_b : vb; drop_a | drop_b : empty; TRUE : slot; esac;",
        ]
    )
    for j, over in zip("ab", [oa, ob], strict=True):
        advance = f"actor = j{j} & phase_{j} = begin_op" if split and over else "FALSE"
        if order.endswith(j):
            advance += f" & phase_{order[0]} = finished"
        lines.extend(
            [
                f"  init(phase_{j}) := begin_op;",
                f"  next(phase_{j}) := case put_{j} : finished; {advance} : create_op; TRUE : phase_{j}; esac;",
            ]
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    data = plan()
    dump(Path(sys.argv[1]), data)
    print(sha(frozen(data)))
