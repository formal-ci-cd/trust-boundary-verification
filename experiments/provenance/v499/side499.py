"""Unobserved secondary reports with name collisions. Commit predictions before using the solver."""

import sys
from collections import Counter
from functools import cache
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v468", "v475")]
import gzip
import json

from basis475 import EXACT, expand
from inputs468 import DAGS, PARENTS, encode, graph_mask, inputs, sha

DAG = tuple(
    d for d in DAGS if not PARENTS[d][3] and all(3 in anc for anc in PARENTS[d][:3])
)
ROOT = graph_mask(("d", j) for j in "abc")
PILOT = (ROOT, "NRN", "010")
GROUPS = tuple(
    product(
        DAG,
        map("".join, product("NR", repeat=3)),
        map("".join, product("01", repeat=3)),
    )
)
NAMES = (
    "no_pr_object_restored",
    "no_pr_object_restored_contents_write",
    "no_pr_artifact_boundary",
)


def cases(g):
    if g == "pilot":
        return product((PILOT,), "u01", "01")
    if g == "rest":
        return product((x for x in GROUPS if x != PILOT), "u", "01")
    raise ValueError(g)


def ident(p, token, split):
    dag, modes, allow = p
    return f"{dag:03x}-{modes}-{allow}-{token}-{split}"


def build(p, token, split):
    dag, modes, allow = p
    files = inputs(dag, modes + "N", split, "1", "1", "SFrw")
    parts = files["source.yml"].split(b"          name: report\n")
    if len(parts) != 5:
        raise ValueError("name layout")
    source = parts[0]
    for j in range(4):
        if j:
            source += parts[j]
        if j < 3:
            slot = b"        continue-on-error: "
            head, match, tail = source.rpartition(slot)
            if not match or tail.splitlines()[0] not in (b"true", b"false"):
                raise ValueError("step")
            source = (
                head
                + match
                + (b"true" if allow[j] == "1" else b"false")
                + b"\n"
                + tail.split(b"\n", 1)[1]
                + b"          name: side\n"
            )
        else:
            source += b"          name: report\n"
    files["source.yml"] = source + parts[4]
    if token != "u":
        cfg = json.loads(files["settings.json"])
        cfg["send_write_tokens"] = token == "1"
        files["settings.json"] = encode(cfg)
    return files


def end_states(p, split):
    dag, modes, allow = p

    # Before the first non-tolerated failure all completed prerequisites count as successes.
    # Once a job fails the send status is forced F, so its skipped descendants need not be visited.
    @cache
    def walk(done, started, occupied):
        if done == 7:
            return frozenset("S")
        final = set()
        for j in range(3):
            u = 1 << j
            if done & u or any(a != 3 and not done & (1 << a) for a in PARENTS[dag][j]):
                continue
            replace = modes[j] == "R" and not started & u
            options = {occupied, False} if replace else {occupied}
            for still in options:
                if replace and split == "1":
                    final.update(walk(done, started | u, still))
                elif still and allow[j] == "0":
                    final.add("F")
                else:
                    final.update(walk(done | u, started, True))
        if not final:
            raise ValueError("missing terminal")
        return frozenset(final)

    return "".join(sorted(walk(0, 0, False)))


def answers(ends, token):
    write = "F" in ends
    gain = write and token != "1"
    out = dict(zip(NAMES, [False, not write, not gain], strict=True))
    initial = {}
    for phase in ("saved", "sent"):
        base = f"no_delivery_object_3_{phase}"
        endings = set()
        groups = [ends] if phase == "saved" else list(ends)
        for issue in "01" if token == "u" else token:
            for group in groups:
                endings.add(
                    (1 if "F" in group and issue == "0" else 0)
                    | (2 if "S" in group or issue == "1" else 0)
                )
        initial[base] = False
        initial[base + "_same_initial"] = not (gain and "S" in ends)
        for i, label in enumerate(EXACT):
            initial[base + "_entry_" + label] = i not in endings
    return {**out, **expand("object_3", initial)}


def registry():
    rows = {}
    stats = Counter()
    for g in ("pilot", "rest"):
        for p, t, s in cases(g):
            y = build(p, t, s)
            k = ident(p, t, s)
            ends = end_states(p, s)
            q = answers(ends, t)
            rows[k] = [
                g,
                sha(encode({n: sha(b) for n, b in y.items()})),
                ends,
                sha(encode(q)),
            ]
            stats[f"{t}{s}-{ends}"] += 1
    if (
        len(rows) != 3204
        or len(DAG) != 25
        or end_states(PILOT, "0") != "F"
        or end_states(PILOT, "1") != "FS"
    ):
        raise ValueError("inventory")
    return {
        "counts": dict(stats),
        "rows": rows,
        "files": {
            f.name: sha(f.read_bytes())
            for f in (
                Path(__file__),
                D / "plan.md",
                V / "v468/inputs468.py",
                V / "v475/basis475.py",
            )
        },
    }


if __name__ == "__main__":
    data = registry()
    p = D / "expected.json.gz"
    if sys.argv[1:] == ["--register"]:
        with p.open("xb") as out:
            out.write(gzip.compress(encode(data), mtime=0))
    if gzip.decompress(p.read_bytes()) != encode(data):
        raise ValueError("commitment")
    print(data["counts"], sha(p.read_bytes()))
