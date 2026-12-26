"""One bit per exact family member. Neither previous answers nor SMV enter the calculation."""

import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / g) for g in ("v431", "v442")]
import design431
import design442
from check431 import table
from check442 import enumerate_orders
from design431 import encode, sha

GROUPS = {"v431": design431, "v442": design442}
LABELS = ("empty", "G", "P", "GP", "M", "GM", "PM", "GPM")
PHASES = ("saved", "sent")


def end_mask(status, guards, rights, variable, writer):
    if status == "X":
        return 4
    active = {p for g, p in zip(guards, rights, strict=True) if g in ("A", status)}
    gain = "w" in active and not writer
    plain = bool(active) and (not gain or (variable and "r" in active))
    missing = not active or variable
    return int(gain) + 2 * int(plain) + 4 * int(missing)


def exact(entries, guards, rights, variable, writers):
    masks = set()
    for writer in writers:
        for alternatives in entries:
            mask = 0
            for status in alternatives:
                mask |= end_mask(status, guards, rights, variable, writer)
            masks.add(mask)
    return "".join("1" if n in masks else "0" for n in range(8))


def predict(group, *args):
    if group == "v431":
        form, allow, delete, fixed, guards, rights, token = args
        entries = [
            {"saved": choices, "sent": set("".join(choices)) - {"X"}}
            for choices in table(form, allow == "1", delete == "0", fixed == "0")
        ]
    elif group == "v442":
        order, modes, split, delete, fixed, reader, token = args
        guards, rights = reader[:2], reader[2:]
        ends = enumerate_orders(order, modes, split, delete, fixed)
        entries = [
            {p: [{status if live == i else "X" for live, status in outcomes}
                 for outcomes in ends[i, p]] for p in PHASES}
            for i in (0, 1)
        ]
    else:
        raise ValueError(group)
    result = []
    for i, phases in enumerate(entries):
        # The first of the two parallel senders explicitly requests read-only.
        writers = {b == "1" and (group == "v431" or i == 1)
                   for b in ("01" if token == "u" else token)}
        result.append({p: exact(phases[p], guards, rights, fixed == "0", writers)
                       for p in PHASES})
    return result


def cases(group):
    generator = GROUPS[group]
    for args in generator.settings():
        yield generator.key(*args), generator.inputs(*args), predict(group, *args)


def snapshot():
    return {g: {k: row for k, _, row in cases(g)} for g in GROUPS}


if __name__ == "__main__":
    print(encode(snapshot()).decode(), end="")
