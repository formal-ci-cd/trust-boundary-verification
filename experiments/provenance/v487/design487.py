"""A product of sender checkpoints and the possible outcomes of a private helper group."""

import sys
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v481", "v482", "v468", "v475")]
from basis475 import EXACT, expand
from check482 import SENT, points, receipts
from forecast481 import predict
from inputs468 import PARENTS, orbits
from inputs481 import TOTAL, at, encode, index, inputs, key, sha

SHAPES = {
    "one": ((),),
    "two": ((), (0,)),
    **{f"h{min(g):03x}": PARENTS[min(g)] for g in orbits()},
}
STUDY = [
    "no_pr_object_restored",
    "no_pr_object_restored_contents_write",
    "no_pr_artifact_boundary",
]
PILOT = {
    index(
        "IAB"[j % 3],
        str(j % 2),
        "u1"[(j // 3) % 2],
        g,
        d,
        ("ab", "ba")[(j // 4) % 2],
        ("rw", "wr")[(j // 2) % 2],
        str((j // 5) % 2),
    )
    for j, (g, d) in enumerate(product("SFA", "DAFKX"))
}


def prepare(i, shape):
    y = inputs(*at(i))
    for j, parents in enumerate(SHAPES[shape]):
        helper = f"  extra{j}:\n"
        if parents:
            helper += "    needs: [" + ", ".join(f"extra{x}" for x in parents) + "]\n"
        y["source.yml"] += (
            helper
            + f"""    runs-on: ubuntu-latest
    permissions: {{contents: read}}
    steps:
      - run: echo memo > note.txt
      - uses: actions/upload-artifact@v4
        with:
          name: extra-{j}
          path: note.txt
"""
        ).encode()
    return y


def forecast(i, with_helpers=True):
    order, fixed, token, gate, dep, names, rights, allow = at(i)
    outcomes = ("DD",) if fixed == "1" else SENT[order]
    auxiliary = ["S"] if fixed == "1" or not with_helpers else ["S", "F"]
    restored = write = gain = False
    bits = []
    for j, source in enumerate("ab"):
        who = names.index(source)
        armed = rights[who] == "w"
        for phase, groups in enumerate(points(order, j, outcomes)):
            options = set()
            choices = [*auxiliary]
            if phase == 0 and len(auxiliary) > 1:
                choices.append("SF")
            for group, aux, issue in product(
                groups, choices, "01" if token == "u" else "1"
            ):
                stronger = armed and (j == 0 or issue == "0")
                mask = 0
                for main, status in product(group, aux):
                    actual_gate = (
                        gate
                        if status == "S" or gate == "A"
                        else ("A" if gate == "F" else "-")
                    )
                    for pair in receipts(main, fixed, actual_gate, dep, names, allow):
                        if pair[who]:
                            restored = True
                            write |= armed
                            gain |= stronger
                            mask |= 1 if stronger else 2
                        else:
                            mask |= 4
                if not mask:
                    raise ValueError(i)
                options.add(mask)
            bits.extend(mask in options for mask in range(8))
        bits.extend([False, False])
    return "".join(str(int(b)) for b in [restored, write, gain, *bits])


def unpack(code):
    if len(code) != 39 or not set(code) <= set("01"):
        raise ValueError("code")
    questions = {n: code[j] == "0" for j, n in enumerate(STUDY)}
    for j in range(2):
        block = code[3 + j * 18 : 21 + j * 18]
        obj = f"object_{j}"
        known = {}
        for q, phase in enumerate(("saved", "sent")):
            group = block[8 * q : 8 * q + 8]
            base = f"no_delivery_{obj}_{phase}"
            known[base] = "1" not in group
            known[base + "_same_initial"] = block[16 + q] == "0"
            for suffix, c in zip(EXACT, group, strict=True):
                known[base + "_entry_" + suffix] = c == "0"
        questions.update(expand(obj, known))
    if len(questions) != 67:
        raise ValueError("scope")
    return questions


def signature(y):
    return sha(encode({n: sha(v) for n, v in y.items()}))


def register():
    if len(SHAPES) != 33 or len(PILOT) != 15:
        raise ValueError("panel")
    inputs_hash = sha256()
    answers = sha256()
    totals = Counter()
    for i in range(TOTAL):
        header = key(*at(i))
        original = forecast(i, False)
        if predict(*at(i)) != original:
            raise ValueError(i)
        expected = forecast(i)
        answers.update(encode([i, header, expected, unpack(expected)]))
        totals["prediction_" + expected[:3]] += 1
        totals["change_any"] += original != expected
        totals["change_primary"] += original[2] != expected[2]
        for s in SHAPES:
            inputs_hash.update(encode([i, s, i in PILOT, signature(prepare(i, s))]))
    return {
        "settings": TOTAL,
        "shapes": SHAPES,
        "pilot": sorted(PILOT),
        "observations": dict(totals),
        "inputs": inputs_hash.hexdigest(),
        "predictions": answers.hexdigest(),
        "sources": {
            n.name: sha(n.read_bytes())
            for n in (
                D / "plan.md",
                Path(__file__),
                V / "v481/inputs481.py",
                V / "v482/check482.py",
                V / "v468/inputs468.py",
                V / "v475/basis475.py",
            )
        },
    }


if __name__ == "__main__":
    reg = register()
    path = D / "registration.json"
    if sys.argv[1:] == ["--register"]:
        with path.open("xb") as f:
            f.write(encode(reg))
    if path.read_bytes() != encode(reg):
        raise ValueError("registration")
    print(reg["observations"], sha(path.read_bytes()))
