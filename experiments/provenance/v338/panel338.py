"""Freeze a structural stress panel on top of the original two-writer reference."""

import sys
from collections import defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v320"), str(V / "v312")]
from expect312 import KEYS
from panel320 import cases, encode
from scale316 import read, require, sha

NAMES = ("amber", "moss", "yarrow", "birch")
SHAPES = {
    "one": [()],
    "parallel": [(), ()],
    "serial": [(), (0,)],
    "fork": [(), (0,), (0,)],
    "join": [(), (), (0, 1)],
    "pairs": [(), (0,), (), (2,)],
    "diamond": [(), (0,), (0,), (1, 2)],
}


def source(c, shape, change=""):
    y = c.files()
    for i, parents in enumerate(SHAPES[shape]):
        control = ""
        if parents:
            control = "    needs: [" + ", ".join(NAMES[j] for j in parents) + "]\n"
        if i == 0 and change == "cross":
            control = "    needs: hazel\n"
        if i == 0 and change == "skip":
            control = "    if: false\n"
        name = (
            "garden-note"
            if change == "shared"
            else "bundle"
            if change == "duplicate"
            else "bundle-" + NAMES[i]
        )
        path = "missing.txt" if change == "missing" else "brief.txt"
        y["source.yml"] += f"""  {NAMES[i]}:
{control}    runs-on: ubuntu-latest
    steps:
      - run: echo part > brief.txt
      - uses: actions/upload-artifact@v4
        with:
          name: {name}
          path: {path}
""".encode()
    if change in ("cancel", "unfixed"):
        cfg = read(y["settings.json"])
        del cfg["disable_cancel_input" if change == "cancel" else "operation_outcome"]
        y["settings.json"] = encode(cfg)
    return y


def expected(c):
    ref = c.predict("optional")["boundary"]
    bits = {
        "no_pr_artifact_boundary": any(x[-1] for x in c.histories("optional")),
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
    }
    for label, phase in [("saved", "C"), ("sent", "D")]:
        s = ref[phase]
        y, n, b, t = s["any"]
        seq = [
            s["seen"],
            y or b,
            n or b,
            b,
            t,
            y,
            n,
            *s["entry"],
            s["trap"],
            s["stall"],
        ]
        bits.update(
            {
                "no_boundary_outcome_" + label + suffix: v
                for suffix, v in zip(KEYS, seq, strict=True)
            }
        )
    require(len(bits) == 29, "questions")
    return bits


def samples():
    groups = defaultdict(list)
    for k, c in cases():
        p = c.predict("optional")["boundary"]["C"]
        kind = (
            "all"
            if p["all_y"]
            else "branch"
            if p["any"][2]
            else "mix"
            if p["any"][0]
            else "none"
        )
        groups[c.order, kind].append((k, c))
    require(len(groups) == 10, "strata")
    for (order, kind), cc in sorted(groups.items()):
        seen = set()
        for k, c in sorted(cc, key=lambda x: sha(("v338/" + x[0]).encode())):
            sig = (
                c.replace,
                c.tolerate,
                tuple(c.request[i] and c.send for i in range(2)),
            )
            if sig not in seen:
                yield order, kind, k, c
                seen.add(sig)
            if len(seen) == 2:
                break
        require(len(seen) == 2, order + kind)


def data():
    for order, kind, k, c in samples():
        for shape in SHAPES:
            yield shape + "-" + k, shape, k, kind, c, ""
    _, kind, k, c = next(z for z in samples() if z[1] == "branch")
    for fault in (
        "cross",
        "skip",
        "cancel",
        "unfixed",
        "missing",
        "shared",
        "duplicate",
    ):
        yield "fault-" + fault, "serial", k, kind, c, fault


def records():
    for tag, shape, k, kind, c, fault in data():
        y = source(c, shape, fault)
        yield (
            tag,
            y,
            {
                "case": k,
                "shape": shape,
                "class": kind,
                "refuse": fault,
                "hashes": {n: sha(x) for n, x in y.items()},
                "answers": None if fault else expected(c),
            },
        )


def registry():
    return {tag: r for tag, _, r in records()}


if __name__ == "__main__":
    rs = registry()
    print(
        sha(encode(rs)),
        len(rs),
        len({tuple(r["hashes"].values()) for r in rs.values()}),
    )
