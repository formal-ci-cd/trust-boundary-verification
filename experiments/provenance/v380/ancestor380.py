"""Independent complete-order predictions for implicit job success under two scopes."""

import json
import sys
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
from itertools import permutations
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v375"))
import register375 as panel
from reference376 import expected
from register375 import features, need, orders, template

MODE = "require_successful_ancestors"
TOOLS = [
    "1c122f539ade29ae48760d995a6acd4dd6695258f833004c05ecb34d480948ea",
    panel.previous.TOOLS[1],
]


def files(k):
    y = panel.inputs(k)
    y["settings.json"] = template.encode({**json.loads(y["settings.json"]), MODE: True})
    return y


@cache
def schedules(mask):
    deps = orders.covers(mask)
    ancestors = [{a for a in range(5) if mask & orders.bit(a, i)} for i in range(5)]
    direct = [{a for a, b in deps if b == i} for i in range(5)]
    serial = [
        order
        for order in permutations(range(5))
        if all(order.index(a) < order.index(b) for a, b in deps)
    ]
    need(serial, "cyclic")
    return ancestors, direct, serial


def classify(k, transitive):
    c, t, gate = k.split("-")
    anc, direct, seq = schedules(int(c, 16))
    soft = int(t, 16)
    states = [set() for _ in range(5)]
    cuts = defaultdict(set)
    missing = False
    for order in seq:
        ok = set()
        failure = set()
        taken = set()
        for i in order:
            if (gate[i] == "D" and not (anc[i] if transitive else direct[i]) <= ok) or (
                gate[i] == "F" and not failure & anc[i]
            ):
                states[i].add("skipped")
                continue
            if i // 2 in taken and not soft & (1 << i):
                failure.add(i)
                states[i].add("failed")
            else:
                ok.add(i)
                states[i].add("done")
            taken.add(i // 2)
        if 4 in ok:
            cuts[order[: order.index(4) + 1]].add(bool(failure))
        else:
            missing = True
    pos = any(True in v for v in cuts.values())
    neg = any(False in v for v in cuts.values())
    result = {
        "no_pr_object_available": bool(cuts),
        "no_pr_object_restored": bool(cuts),
        "no_pr_artifact_boundary": pos,
        "to_success": neg,
        "to_failure": pos,
        "joint": False,
        "terminal_without_receipt": missing,
    }
    for i, s in enumerate(states):
        for q in ("failed", "done", "skipped"):
            result[f"j{i}_{q}"] = q in s
    for phase in ("saved", "sent"):
        entries = (
            list(cuts.values())
            if phase == "saved"
            else [{r} for r, exists in ((True, pos), (False, neg)) if exists]
        )
        split = {True, False} in entries
        answers = [
            bool(cuts),
            pos,
            neg,
            split,
            False,
            pos,
            neg,
            {True} in entries,
            {False} in entries,
            split,
            False,
            False,
            bool(cuts),
        ]
        for field, y in zip(template.KEYS, answers, strict=True):
            result[f"no_boundary_outcome_{phase}{field}"] = y
    return result


def forecast():
    first, selected, _ = panel.keys()
    headers = sorted(expected(selected[0]))
    all_rows = {}
    cells = defaultdict(Counter)
    changes = defaultdict(Counter)
    pin = sha256()
    old_pin = sha256()
    for k in selected:
        mode = k[-5:]
        old = classify(k, False)
        new = classify(k, True)
        need(sorted(new) == headers and old == expected(k), k)
        y = files(k)
        old_pin.update(template.encode([k, panel.identify(k), old]))
        inputs = {n: template.digest(v) for n, v in y.items()}
        pin.update(template.encode([k, inputs, new]))
        all_rows[k] = (
            "".join(str(int(new[n])) for n in headers),
            template.digest(template.encode(inputs)),
        )
        cells[mode].update({n: int(v) for n, v in features(new).items()})
        changes[mode]["settings"] += int(old != new)
        for n in new:
            if new[n] != old[n]:
                changes[mode][n + ("_lost" if old[n] else "_gained")] += 1
    old_exp = json.loads((HERE.parent / "v375/expected.json").read_bytes())
    need(old_pin.hexdigest() == old_exp["digest"], "old cases")
    return {
        "labels": headers,
        "digest": pin.hexdigest(),
        "pilot": sorted(first),
        "size": len(selected),
        "questions": 48 * len(selected),
        "counts": cells,
        "changes": changes,
    }, all_rows


if __name__ == "__main__":
    print(json.dumps(forecast()[0], indent=2, sort_keys=True))
