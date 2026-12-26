"""Replay all distinct fixed state/input sequences within each of the 544 synthetic inputs."""

import json
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v427", "v410")]
from replay427 import dump, normalize, read, replay, require, sha
from select410 import SOLVER, setup


def rows(stage):
    cases, ids, prior = setup(stage)
    a, b, c = [
        read((V / (f"v{n}") / (stage + ".json")).read_bytes())["rows"]
        for n in (410, 415, 422)
    ]
    require(set(a) == set(b) == set(c) == set(ids), "inventories")
    return {
        k: (
            cases[k][2],
            cases[k][3],
            prior[k]["negative"],
            [
                a[k]["logs"]["all"],
                a[k]["logs"]["some"],
                b[k]["standard"]["log"],
                b[k]["ag"]["log"],
                c[k]["log"],
            ],
        )
        for k in ids
    }


def validate(doc, stage):
    ref = rows(stage)
    require(ref.keys() == doc["rows"].keys() and doc["solver"] == SOLVER, "scope")
    totals = Counter()
    for k, r in doc["rows"].items():
        seq = r["sequences"]
        runs = r["runs"]
        require(
            len(runs) == 5
            and len(runs[0]) == len(runs[4]) == ref[k][2]
            and runs[2].keys() == runs[3].keys()
            and runs[2].keys() <= runs[1].keys() <= runs[0].keys() == runs[4].keys(),
            "inclusion",
        )
        require(
            {i for arm in runs for i in arm.values()} == set(range(len(seq))),
            "sequence coverage",
        )
        for i, (count, stamp, xml, log) in enumerate(seq):
            require(
                count >= 0
                and all(len(bytes.fromhex(t)) == 32 for t in (stamp, xml, log))
                and all(other[1] != stamp for other in seq[:i]),
                "sequence",
            )
            if count == 0:
                require(
                    all(
                        n == "no_pr_placement_context"
                        for arm in runs
                        for n, j in arm.items()
                        if j == i
                    ),
                    "zero-step identity",
                )
                totals["initial_only"] += 1
            totals["unique_transitions"] += count
        for i, arm in enumerate(runs):
            totals["paths"] += len(arm)
            totals["transitions"] += sum(seq[j][0] for j in arm.values())
            if i:
                totals[f"changed_vs_full_{i}"] += sum(
                    runs[0][n] != j for n, j in arm.items()
                )
        totals["unique_paths"] += len(seq)
        totals["models"] += 1
    print(stage, dict(totals), flush=True)
    return totals


def trial(root, dirs, stage, item):
    k, (model, mapping, _, pins) = item
    seq = []
    known = {}
    runs = []
    truth = {}
    for loc, fn, pin in zip(
        [0, 0, 1, 1, 2],
        ["all.out", "some.out", "standard.out", "ag.out", "raw.log"],
        pins,
        strict=True,
    ):
        d = dirs[loc] / stage / k
        raw = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        txt = (d / fn).read_bytes()
        require(
            [sha(raw), sha(meta), sha(txt)] == [model, mapping, pin], (k, fn, "archive")
        )
        m = read(meta)
        [_, blob] = txt.split(b"--- verification summary ---\n")
        r = read(blob)
        require(
            r["status"] == "completed-with-unknown-coverage"
            and r["initial_states_nonempty"] is True
            and r["ctl_initial_states_nonempty"] is True,
            "domain",
        )
        lookup = {q: n for n, q in m["properties"].items()}
        require(len(lookup) == len(m["properties"]), "aliases")
        neg = set()
        for a in r["properties"]:
            n = lookup[a["expression"]]
            require(
                truth.setdefault(n, a["value"]) is a["value"], "conflicting response"
            )
            if not a["value"]:
                neg.add(n)
        run = {}
        for w in r["witnesses"]:
            n = lookup[w["property"]]
            require(n not in run and n in neg, "witness label")
            xs, us, _ = normalize(
                w["states"], m, allow_initial=n == "no_pr_placement_context"
            )
            stamp = sha(
                json.dumps([xs, us], sort_keys=True, separators=(",", ":")).encode()
            )
            if stamp not in known:
                with TemporaryDirectory(dir=root) as td:
                    path = Path(td)
                    (path / "pair.smv").write_bytes(raw)
                    xml, log, *_ = replay(path, xs, us, False)
                known[stamp] = len(seq)
                seq.append([len(us), stamp, xml, log])
            run[n] = known[stamp]
        require(run.keys() == neg, "negative coverage")
        runs.append(run)
    return k, {"sequences": seq, "runs": runs}


def main(root, stage, dirs):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        len(dirs) == 3
        and sha(Path(shutil.which("NuSMV")).read_bytes()) == SOLVER
        and stage in ("pilot", "rest"),
        "tools",
    )
    if stage == "rest":
        validate(read((root / "pilot/results.json").read_bytes()), "pilot")
    folder = root / stage
    folder.mkdir()
    ref = rows(stage)
    done = {}
    with ProcessPoolExecutor(12) as pool:
        for k, row in pool.map(
            trial, repeat(folder), repeat(dirs), repeat(stage), ref.items()
        ):
            done[k] = row
            if len(done) % 50 == 0:
                print(len(done), flush=True)
    doc = {"rows": done, "solver": SOLVER}
    validate(doc, stage)
    dump(folder / "results.json", doc)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), sys.argv[2], list(map(Path, sys.argv[3:])))
    else:
        import gzip

        print(
            sum(
                (
                    validate(
                        read(gzip.decompress((D / (g + ".json.gz")).read_bytes())), g
                    )
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
