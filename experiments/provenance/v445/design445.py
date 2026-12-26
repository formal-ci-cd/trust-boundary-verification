"""State-only CTL probes and closed-form forecasts for the v442 input family."""

import sys
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v442"))
from design442 import encode, inputs, key, settings, sha

VARIANTS = ("main", "rollback", "empty")
PILOT = {
    key(order, modes, *bits, "SFrw", "0")
    for order, modes in (("free", "RR"), ("ab", "NR"), ("ba", "RN"))
    for bits in product("01", repeat=3)
}


def formulas(order, modes, split, delete, fixed, reader, token):
    probes = {}
    for i, mode in enumerate(modes):
        old, new = f"object_{1 - i}", f"object_{i}"
        pc = f"pc_j{i}"
        pending = f"artifact_pending_j{i}_s1"
        two = mode == "R" and split == "1"
        start = f"({pc} = s1) & {old} & !{new}"
        if two:
            start += f" & !{pending}"
        for outcome, remains in (("loss", "!" + old), ("keep", old)):
            end = f"EX (({pc} = failed) & !{new} & {remains})"
            if two:
                end = f"EX (({pc} = s1) & {pending} & {end})"
            probes[f"no_j{i}_failure_{outcome}"] = f"AG !({start} & {end})"
    return probes


def predict(order, modes, split, delete, fixed, reader, token, *, variant="main"):
    if variant not in VARIANTS:
        raise ValueError(variant)
    result = {}
    for i, mode in enumerate(modes):
        second = order == "free" or order[1] == "ab"[i]
        failed_creation = second and mode == "R" and fixed == "0"
        rolls_back = variant == "rollback" and split == "0"
        result[f"no_j{i}_failure_loss"] = failed_creation and not rolls_back
        result[f"no_j{i}_failure_keep"] = (
            second and (mode == "N" or delete == "0")
        ) or (failed_creation and rolls_back)
    return result


def cases():
    for args in settings():
        yield key(*args), inputs(*args), predict(*args)


def snapshot():
    return {
        key(*a): {
            "inputs": sha(encode({n: sha(v) for n, v in inputs(*a).items()})),
            "formulas": sha(encode(formulas(*a))),
            "pilot": key(*a) in PILOT,
            "answers": {v: predict(*a, variant=v) for v in VARIANTS},
        }
        for a in settings()
    }


if __name__ == "__main__":
    print(encode(snapshot()).decode(), end="")
