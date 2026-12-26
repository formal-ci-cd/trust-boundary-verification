"""Recover the complete joined paths and compare SAT trace inputs with no solver installed."""

import gzip
import sys
from collections import Counter
from pathlib import Path

from entry510 import (
    PROPS,
    D,
    V,
    check,
    encode,
    frames,
    normalize,
    read,
    require,
    restart,
    sha,
    tasks,
)

sys.path.insert(0, str(V / "v490"))
from archive490 import delta, expand, fingerprint


def recover(work, old):
    archive = {}
    for g in ("pilot", "rest"):
        data = read((work / g / "results.json").read_bytes())
        check(g, data)
        for tag, (k, mode, n) in tasks(g).items():
            row = data["rows"][tag]
            src = old / g / f"{k}-{mode}"
            d = work / g / tag
            for folder, label, key in (
                (src, "pair.smv", "model"),
                (src, "pair.smv.map.json", "map"),
                (d, "pair.smv", "probe"),
            ):
                require(sha((folder / label).read_bytes()) == row[key], tag)
            model = (src / "pair.smv").read_bytes()
            m = read((src / "pair.smv.map.json").read_bytes())
            xs, us = frames((d / "prefix-full.xml").read_bytes(), m, True)
            fresh, stable = restart(model, m, xs[-1])
            require(sha(fresh) == row["probe"] and stable == row["core"], tag)
            payload = (d / "pin.json").read_bytes()
            require(sha(payload) == row["verify"]["log"], tag)
            ends = {}
            for w in read(payload)["witnesses"]:
                [c] = [j for j, name in PROPS.items() if name == w["property"]]
                ys, vs, loops = normalize(w["states"], m)
                require(not loops and ys[0] == xs[-1] and c not in ends, tag)
                ends[c] = [delta(ys), delta(vs)]
            archive[tag] = {"prefix": [delta(xs), delta(us)], "suffix": ends}
    return archive


def validate(archive, work=None):
    counts = Counter()
    needed = set()
    for g in ("pilot", "rest"):
        ledger = D / f"{g}.json" if work is None else work / g / "results.json"
        data = read(ledger.read_bytes())
        check(g, data)
        for tag, (k, mode, n) in tasks(g).items():
            needed.add(tag)
            record = data["rows"][tag]
            xs, us = map(expand, archive[tag]["prefix"])
            require(
                fingerprint(xs, us) == record["prefix"][0]
                and len(us) + 1 == len(xs) == 3 * n + 4
                and len(xs[-1]) == record["symbols"]
                and sha(encode(xs[-1])) == record["state"],
                tag,
            )
            require(
                xs[-2]["object_0"] == "FALSE"
                and xs[-1]["object_0"] == "TRUE"
                and [x["actor"] for x in us]
                == [str(j + 1) for j in [*range(1, n + 1), 0] for _ in range(3)],
                tag,
            )
            require(
                {
                    q
                    for q, v in xs[-1].items()
                    if q.startswith("artifact_pending_") and v == "TRUE"
                }
                == {f"artifact_pending_j{j}_s1" for j in range(1, n + 1)},
                tag,
            )
            branches = archive[tag]["suffix"]
            require(branches.keys() == record["joined"].keys(), tag)
            for c, (a, b) in branches.items():
                ys, vs = map(expand, (a, b))
                require(
                    ys[0] == xs[-1]
                    and fingerprint(ys, vs) == record["verify"]["paths"]["q_" + c][4],
                    tag,
                )
                require(
                    fingerprint(xs[:-1] + ys, us + vs) == record["joined"][c][1], tag
                )
                end = ys[-1]
                require(
                    all(
                        end[f"pc_j{j}"] in ("done", "failed", "skipped")
                        for j in range(2 * k + 3)
                    ),
                    tag,
                )
                received = [
                    name
                    for name, v in end.items()
                    if name.endswith("_pr_restored") and v == "TRUE"
                ]
                require(len(received) == 1, tag)
                if c == "G":
                    require(
                        end["object_0"] == "TRUE" and end[f"pc_j{2 * k + 2}"] == "done",
                        tag,
                    )
                else:
                    require(c == "M" and end["object_0"] == "FALSE", tag)
                counts[c] += 1
    require(needed == archive.keys(), "group")
    print(counts)


if __name__ == "__main__":
    path = D / "paths.json.gz"
    if len(sys.argv) > 1:
        work, source = map(Path, sys.argv[1:])
        path = work / "paths.json.gz"
        content = recover(work, source)
        validate(content, work)
        with path.open("xb") as f:
            f.write(gzip.compress(encode(content), mtime=0))
    else:
        validate(read(gzip.decompress(path.read_bytes())))
