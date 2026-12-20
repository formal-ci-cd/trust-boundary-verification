"""Only generate inert length variants of the predeclared two-run tests."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from collections import Counter
import sys, time, resource, argparse, shutil, itertools

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v79"))
from design import fixture, reference, canonical, sha
from experiment import build, emit, digest, read, require
from cli import verify

LENGTHS = (0, 1, 4, 8, 16, 24, 32, 48, 64, 96, 128, 160, 192, 224, 256)
METHODS = ("sat", "deep", "bdd", "ctl")


def design():
    all_cases = {}
    for n in LENGTHS:
        for pos, medium, gate in itertools.product(
            ("before_save", "before_receive"),
            ("artifact", "cache-main", "cache-pr"),
            [True, False],
        ):
            if n == 0 and pos == "before_receive":
                continue
            x = dict(
                medium="artifact" if medium == "artifact" else "cache",
                origin="main" if medium == "cache-main" else "fork",
                label="amber",
                create=True,
                save=True,
                enabled=True,
                receive=gate,
                permission="read",
                after="delete",
            )
            f = fixture(x)
            a = "reader.yml" if pos == "before_receive" else "source.yml"
            # Only length changes. Fresh literals would simultaneously grow the value domain.
            pad = "      - run: echo tick > scratch.txt\n" * n
            f[a] = f[a].replace(b"    steps:\n", b"    steps:\n" + pad.encode())
            k = f"{n:03d}-{pos}-{medium}-{int(gate)}"
            all_cases[k] = (
                dict(
                    n=n,
                    pos=pos,
                    files={name: sha(v) for name, v in f.items()},
                    expected="reach" if reference(x)["place"] else "unreachable",
                ),
                f,
            )
    return all_cases


def freeze(d):
    pairs = design()
    plan = {k: r for k, (r, _) in pairs.items()}
    require(
        len(
            {
                (
                    r["files"]["source.yml"],
                    r["files"]["reader.yml"],
                    r["files"]["settings.json"],
                )
                for r in plan.values()
            }
        )
        == len(plan),
        "duplicates",
    )
    emit(d / "design.json", plan)
    return pairs


def validate(b):
    require(digest(b) == read(V / "v79/summary.json")["compiler"], "binary")
    require(
        digest(Path(shutil.which("NuSMV"))) == read(V / "v76/summary.json")["solver"],
        "solver",
    )
    resource.setrlimit(resource.RLIMIT_AS, (7 << 30, 7 << 30))


def generate(b, d, audit):
    pairs = freeze(d)

    def one(k):
        r, f = pairs[k]
        folder = d / "models" / k
        m = build(b, folder, f, audit, ["--step-limit", "259"])
        require(
            not isinstance(m, str) and m["primary_property"] == "no_run_pair_placement",
            "build " + k,
        )
        expected = [2, 2]
        expected[int(r["pos"] == "before_receive")] += r["n"]
        require([len(j["steps"]) for j in m["ir"]["jobs"]] == expected, "step count")
        [p] = m["run_pair"]["placements"]
        require(
            (p["receipt"]["job"], p["receipt"]["step"]) == (1, expected[1] - 2), "step"
        )
        model = folder / "pair.smv"
        return dict(
            model=digest(model),
            mapping=digest(folder / "pair.smv.map.json"),
            bytes=model.stat().st_size,
            variables=len(m["variables"]),
        )

    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(pairs, pool.map(one, pairs), strict=True))
    emit(d / "models.json", rows)
    print(
        len(rows),
        digest(d / "design.json"),
        digest(d / "models.json"),
        max(r["bytes"] for r in rows.values()),
        flush=True,
    )


def run(a):
    d = a.root
    b = a.binary.resolve()
    validate(b)
    if a.stage == "build":
        return generate(b, d, a.audit)
    pairs = freeze(d)
    compiled = read(d / "models.json")
    prior = read(d / "main.json") if a.stage == "extended" else None
    tasks = []
    for k, (r, _) in pairs.items():
        if a.stage == "pilot" and r["n"] not in (0, 4, 16):
            continue
        for method in METHODS:
            key = method + "/" + k
            if prior is not None and (
                prior[key]["answer"] != "unknown" or method == "sat"
            ):
                continue
            tasks.append((method, k))
    # Begin with long cases to avoid leaving only one large model running at the end.
    tasks.sort(key=lambda t: (-pairs[t[1]][0]["n"], t[1], t[0]))
    if a.shards > 1:
        tasks = tasks[a.shard :: a.shards]
    name = a.stage if a.shards == 1 else f"{a.stage}-{a.shard}-of-{a.shards}"
    dest = d / name
    limit = a.limit

    def trial(task):
        method, k = task
        record = pairs[k][0]
        model = d / "models" / k / "pair.smv"
        require(
            digest(model) == compiled[k]["model"]
            and digest(model.with_suffix(".smv.map.json")) == compiled[k]["mapping"],
            "model",
        )
        out = dest / method / k
        if a.audit and not (out / "record.json").exists():
            return None
        depth = 32 if method != "deep" else max(40, record["n"] + 16)
        actual = "sat" if method == "deep" else method
        if a.until and not a.audit and time.time() + limit + 30 >= a.until:
            return None
        row = verify(b, model, out, actual, limit, a.audit, depth)
        require(row["answer"] in (record["expected"], "unknown"), "counterexample " + k)
        return row

    records = {}
    if not a.audit:
        dest.mkdir()
    print(name, len(tasks), flush=True)
    with ThreadPoolExecutor(a.workers) as pool:
        pending = {pool.submit(trial, t): "/".join(t) for t in tasks}
        for n, f in enumerate(as_completed(pending), 1):
            records[pending[f]] = f.result()
            if n % 16 == 0:
                print(
                    time.strftime("%H:%M:%S"),
                    n,
                    Counter(v["status"] if v else "deferred" for v in records.values()),
                    flush=True,
                )
    emit(d / (name + ".json"), records)
    print(
        name,
        Counter(
            (k.split("/")[0], v["answer"] if v else "deferred")
            for k, v in records.items()
        ),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("stage", choices=["build", "pilot", "main", "extended"])
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--limit", type=int, default=300)
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--until", type=int)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
