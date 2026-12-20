"""Serial Mac recheck on the existing tiny synthetic fixtures, with no workflow execution."""

import argparse, sys, shutil, platform
from collections import defaultdict, Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v101"))
from stages import unpack, require, emit, read, build, verify, digest, extract, sha


def samples():
    for name in ("base", "revision", "jobs"):
        data, plan = unpack(name)
        groups = defaultdict(list)
        for k, r in plan.items():
            groups[k[0], tuple(r["expected"])].append(k)
        for (group, answers), keys in sorted(groups.items()):
            for k in sorted(keys, key=lambda k: sha(k.encode()))[:4]:
                yield name, k, data[k], plan[k]


def export(s, d):
    core = read(V / "v101/summary.json")
    require(digest(s / "plan.json") == core["plan"], "frozen")
    original = read(s / "plan.json")
    reference = {k: read(s / k / "rows.json") for k in core["hashes"]}
    require(
        all(digest(s / k / "rows.json") == v for k, v in core["hashes"].items()),
        "frozen rows",
    )
    selected = {}
    for name, k, _, x in samples():
        r = reference[name][k]
        require(x == original[name][k] and r["full"] == x["expected"], "original")
        selected[k] = dict(
            group=name, model=r["model"], mapping=r["mapping"], full=r["full"]
        )
    emit(d, selected)
    print(len(selected), digest(d))


def run(a):
    d = a.root
    if not a.audit:
        d.mkdir()
    b = a.binary.resolve()
    results = {}
    for name, k, (f, args), spec in samples():
        folder = d / k
        require({n: sha(v) for n, v in f.items()} == spec["files"], "hash")
        m = build(b, folder, f, a.audit, [*args, "--trace-pr-placement", "stages"])
        require(isinstance(m, dict), "compile")
        p = folder / "pair.smv"
        v = verify(b, p, folder / "ctl", "ctl", 160, a.audit)
        full = (
            extract(read(folder / "ctl/answer.json"))
            if v["answer"] != "unknown"
            else ["unknown"] * 4
        )
        results[k] = dict(
            group=name,
            model=digest(p),
            mapping=digest(p.with_suffix(".smv.map.json")),
            full=full,
        )
        if len(results) % 12 == 0:
            print(len(results), flush=True)
    emit(d / "results.json", results)
    emit(
        d / "system.json",
        dict(
            binary=digest(b),
            solver=digest(Path(shutil.which("NuSMV"))),
            machine=platform.machine(),
            system=platform.system(),
        ),
    )
    print(len(results))


def compare(a):
    d = a.root
    ref = read(a.archive)
    got = read(d / "results.json")
    require(ref.keys() == got.keys() == {k for _, k, _, _ in samples()}, "membership")
    counts = Counter()
    diffs = defaultdict(list)
    for k in got:
        for n in ["group", "model", "mapping", "full"]:
            if got[k][n] == ref[k][n]:
                counts[n] += 1
            else:
                diffs[k].append(n)
    emit(
        d / "summary.json",
        dict(
            original=digest(a.archive),
            new=digest(d / "results.json"),
            environment=read(d / "system.json"),
            rows=len(got),
            match=counts,
            fields=dict(diffs),
        ),
    )
    print(counts, len(diffs))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["export", "run", "compare"])
    p.add_argument("root", type=Path)
    for name in ("binary", "archive"):
        p.add_argument("--" + name, type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    if a.mode == "export":
        export(a.archive, a.root)
    elif a.mode == "run":
        run(a)
    else:
        compare(a)
