"""A narrow, additional proof for the large cache-only receipt monitor.

No claim that it can actually fire. Only recognize a literal conjunction with
the saved object before the final choice test. Refuse any different grammar.
"""

import itertools
import json
import re
import sys
from collections import Counter
from pathlib import Path

from cohort import digest, objects, require
from inspect_results import read


def step(r, h, o, s, g, t, a, b):
    # r receipt, h seen, o object, s success, g guard remainder,
    # t transfer, a union of receipts, b union of triggering branches.
    receipt = r or (g and o)
    seen = h or (o and s)
    return (not receipt or seen) and ((t or b) == (a or b))


def algebra():
    cases = list(itertools.product([False, True], repeat=8))
    # Exhaust all Boolean valuations of the induction step and two bad relaxations.
    valid = [x for x in cases if (not x[0] or x[1]) and (not x[2] or x[3]) and x[5] == x[6]]
    require(all(step(*x) for x in valid), "induction")
    require(not step(False, False, True, False, True, False, False, True), "lost source guard")
    require(not step(True, False, False, False, False, False, False, False), "lost history")
    return len(valid)


def match(save, text):
    prefix, addition = text.split("\nVAR\n  v3_seen_", 1)
    require(objects.project(prefix) == save, "base not identical")
    pairs = re.findall(r"\((object_receipt_\d+) & !(v3_seen_object_\d+)\)", addition)
    require(len(dict(pairs)) == len(pairs) > 0, "missing receipt")
    guards = {}
    for name, body in re.findall(
        r"^  next\((object_receipt_\d+|transfer)\) := case\n((?:    [^\n]*\n)+)  esac;$",
        prefix,
        re.MULTILINE,
    ):
        lines = body.splitlines()
        require(name not in guards and lines[-1] == f"    TRUE : {name};", "latch")
        require(all(x.endswith(" : TRUE;") for x in lines[:-1]), "effect")
        guards[name] = lines[:-1]
    require(set(guards) == set(dict(pairs)) | {"transfer"}, "unbound receipt")
    initial = re.findall(
        r"^  init\((object_receipt_\d+|transfer)\) := FALSE;$", prefix, re.MULTILINE
    )
    require(set(initial) == guards.keys() and len(initial) == len(guards), "initial")
    require(Counter(g for r, _ in pairs for g in guards[r]) == Counter(guards["transfer"]), "union")
    # Restrict the checker to this generated case pattern, with a single outer
    # conjunction. A nested disjunction cannot bypass the object test.
    base = dict(
        re.findall(
            r"\((object_\d+) & !\((outcome_j\d+_s\d+ = v73756363657373)\)\)",
            save.split("  v3_inconsistent := ")[1].split(";")[0],
        )
    )
    histories = {}
    bad = ["v3_not_inductive"]
    for r, h in pairs:
        o = h.removeprefix("v3_seen_")
        histories[h] = f"({o} & {base[o]})"
        bad.append(f"({r} & !{h})")
        for g in guards[r]:
            left, sep, tail = g.partition(" & " + o + " & ")
            require(sep and re.fullmatch(r"choice_j\d+_s\d+ = \d+\) : TRUE;", tail), "guard suffix")
            guard = left.strip()
            require(guard.startswith("((") and guard.endswith(")"), "nested prefix")
            depth = 0
            for c in guard[2:-1]:
                depth += (c == "(") - (c == ")")
                require(depth >= 0 and c not in ";:#", "guard structure")
            require(depth == 0, "outer parentheses")
    bad.append("!(transfer <-> v3_received)")
    suffix = "\nVAR\n" + "".join(f"  {k} : boolean;\n" for k in histories) + "ASSIGN\n"
    suffix += "".join(
        f"  init({k}) := FALSE;\n  next({k}) := {k} | {v};\n" for k, v in histories.items()
    )
    suffix += (
        "DEFINE\n  v3_received := "
        + objects.join([r for r, h in pairs])
        + ";\n  v3_wrong_order := "
        + objects.join(bad)
        + ";\n"
    )
    require(text == prefix + suffix, "monitor mismatch")
    return {
        "receipts": len(pairs),
        "objects": len(histories),
        "guards": len(guards["transfer"]),
        "induction_rows": algebra(),
    }


def main(root):
    k = "238"
    save = root / "final/save" / f"{k}.smv"
    model = root / "final/object" / f"{k}.smv"
    result = read(root / "full", root / "xeon", "save")[k]
    require(
        result["model"] == digest(save) and result["invariant"] == "proved", "missing prior proof"
    )
    record = match(save.read_text(), model.read_text())
    record.update(save=digest(save), model=digest(model), log=result["sha"])
    print(record)
    (root / "decomposition.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
