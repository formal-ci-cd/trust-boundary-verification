"""Finite reference data. No SMV, compiler or solver input."""

import sys
from itertools import permutations, product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{v}") for v in (234, 161, 162)]
import cases
import design as multi
import timing234
from timing234 import encode, require, sha


def policy(sender, receiver, name):
    return {
        "from_job": sender,
        "from_step": 1,
        "to_job": receiver,
        "to_step": 0,
        "name": name,
    }


def answers(starts, ends, write):
    def stages(states):
        nonempty = bool(states)
        pos = any(True in values for values in states)
        neg = any(False in values for values in states)
        mixed = any(len(values) == 2 for values in states)
        return [nonempty, pos, neg, mixed, False]

    c, d = stages(starts), stages(ends)
    return [c[0], c[1], c[1] and write, *c, *d]


def fixed(saved, yes, no, mixed, write):
    at_end = [{v} for v, active in [(True, yes), (False, no)] if saved and active]
    return answers([{True, False}] if mixed else at_end, at_end, write)


def histories(modes):
    # A prefix fixes both the actual order and the outcome of every deletion already made.
    for order in permutations("abc"):
        for choices in product(
            *[([0, 1] if modes[ord(j) - 97] >= 3 else [0]) for j in order]
        ):
            owner = None
            failure = False
            path = []
            for j, deleted in zip(order, choices, strict=True):
                mode = modes[ord(j) - 97]
                if mode:
                    if not owner or deleted:
                        owner = j
                    elif mode in (1, 3):
                        failure = True
                path.append((j, deleted, owner))
            yield path, ("review" if failure else "report"), owner


def three(modes):
    paths = list(histories(modes))
    outcomes = sorted({job + "_" + owner for _, job, owner in paths if owner})
    require(
        outcomes == multi.direct(modes) == multi.bfs(modes)[0], "reference agreement"
    )
    routes = []
    for src, dst in product("abc", ("report", "review")):
        prefixes = {}
        ends = []
        for path, reader, owner in paths:
            yes = (reader, owner) == (dst, src)
            for i, (_, _, o) in enumerate(path, 1):
                if o == src:
                    prefixes.setdefault(tuple(path[:i]), set()).add(yes)
            if owner == src:
                ends.append({yes})
        routes.append(
            (
                policy(src, dst, "card"),
                answers(list(prefixes.values()), ends, dst == "review"),
            )
        )
    return routes


def material():
    for key, row in timing234.design().items():
        y = timing234.files(row["args"], row["late"])
        head, tail = y["reader.yml"].decode().split("  receive:\n")
        body = tail[tail.index("    steps:") :]
        w = row["args"][-1]
        report = (
            "  report:\n    runs-on: ubuntu-latest\n    permissions: {actions: read, contents: "
            + ("read" if w else "write")
            + "}\n"
            + body
        )
        receive = "  receive:\n" + tail
        p = row["predicted"]
        for label, jobs in [("a", receive + report), ("b", report + receive)]:
            files = {**y, "reader.yml": (head + jobs).encode()}
            yield (
                "A-" + key + "-" + label,
                files,
                [
                    (
                        policy("author0", "receive", "bundle"),
                        fixed(True, p["yes"], p["no"], p["branch"], w),
                    ),
                    (
                        policy("author0", "report", "bundle"),
                        fixed(True, True, False, False, not w),
                    ),
                ],
            )
    for key, y, p in cases.cases():
        rows = []
        for job, w in [("review", key[-2]), ("report", key[-3])]:
            rows.append(
                (
                    policy("send", job, "receipt"),
                    fixed(key[0] == "1", p[job], not p[job], False, w == "1"),
                )
            )
        yield "B-" + key, y, rows
    for modes in product(range(5), repeat=3):
        yield "C-" + "".join(map(str, modes)), multi.material(modes), three(modes)


def registry():
    out = {}
    for k, f, rows in material():
        require(k not in out, "unique")
        out[k] = {"sha": {n: sha(t) for n, t in f.items()}, "routes": rows}
    require(
        len(out) == 573 and sum(len(r["routes"]) for r in out.values()) == 1646, "size"
    )
    return out


if __name__ == "__main__":
    data = registry()
    print(sha(encode(data)))
    for group in "ABC":
        truth = [
            v for k, r in data.items() if k.startswith(group) for p, v in r["routes"]
        ]
        print(group, len(truth), [sum(x) for x in zip(*truth, strict=True)])
