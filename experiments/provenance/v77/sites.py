"""Count observable links only. Keep the archived SMVs immutable."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys, subprocess
from receipt77 import V, read, write, emit, require, digest, check_solver, cases


def compile_model(binary, source, folder, extra, audit):
    args = read(source / "trial.json")["flags"].copy()
    require(
        args[:2] == ["compile", "./input.yml"] and args.count("--output") == 1, "input"
    )
    model = folder / "out.smv"
    mapping = folder / "out.smv.map.json"
    args[args.index("--output") + 1] = str(model.resolve())
    args += extra
    if not audit:
        folder.mkdir(parents=True)
        with (folder / "compile.log").open("xb") as f:
            proc = subprocess.run(
                [binary, *args],
                cwd=source,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=False,
            )
        write(
            folder / "args.json",
            dict(
                args=args,
                exit=proc.returncode,
                log=digest(folder / "compile.log"),
                binary=digest(binary),
            ),
        )
    r = read(folder / "args.json")
    require(
        r["args"] == args
        and r["exit"] in (0, 1)
        and digest(folder / "compile.log") == r["log"]
        and r["binary"] == digest(binary),
        "compile",
    )
    if r["exit"]:
        return None
    return read(mapping)


def key(r):
    return (r["job"], r["step"], r["object"], r.get("relative_path"), r["destination"])


def links(m):
    index = {u["symbol"]: u for u in m.get("use_sites", [])}
    readers = m["received_reads"]
    require(not readers["missing"], "missing paths")

    def positions(kind):
        return [
            (index[r["site"]]["job"], index[r["site"]]["step"]) for r in readers[kind]
        ]

    uses = Counter(positions("explicit"))
    opaque = set(positions("opaque"))
    rs = m.get("member_receipts", [])
    counts = Counter()
    pairs = []
    for group, rows in [("objects", m["object_receipts"]), ("members", rs)]:
        counts[group] = len(rows)
        for i, r in enumerate(rows):

            def after(pos):
                return r["job"] == pos[0] and r["step"] < pos[1]

            later = [pos for pos in uses if after(pos)]
            counts[group + "_explicit"] += bool(later)
            counts[group + "_opaque"] += any(after(p) for p in opaque)
            if group == "members":
                for p in later:
                    if uses[p] == 1:
                        pairs.append([i, p[1]])
    counts["links"] = len(pairs)
    return dict(counts=dict(counts), pairs=pairs)


def main(b, root, d, audit):
    check_solver()
    require(digest(b) == read(V / "v76/summary.json")["compiler"], "binary")
    cohort, _ = cases(root)
    require(cohort == read(d / "cohort.json"), "inputs")

    def one(k):
        source = root / "external" / k / cohort["external"][k]["arm"]
        folder = d / "sites" / k
        old = read(source / "model.smv.map.json")
        m = compile_model(
            b,
            source,
            folder,
            [
                "--track-received-paths",
                "--trace-write-scope",
                "contents",
                "--opaque-flow",
                "per-output",
            ],
            audit,
        )
        if m is None:
            return dict(status="rejected")
        for field in ("object_receipts", "member_receipts"):
            require(
                list(map(key, m.get(field, []))) == list(map(key, old.get(field, []))),
                "identity",
            )
        return dict(
            status="ok",
            model=digest(folder / "out.smv"),
            mapping=digest(folder / "out.smv.map.json"),
            **links(m),
        )

    names = sorted(cohort["external"])
    with ThreadPoolExecutor(6) as pool:
        info = dict(zip(names, pool.map(one, names), strict=True))
    emit(d / "sites.json", info)
    print(Counter(r["status"] for r in info.values()))
    c = Counter()
    cc = Counter()
    for r in info.values():
        c.update(r.get("counts", {}))
        cc.update(k for k, v in r.get("counts", {}).items() if v)
    print(c, cc)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), sys.argv[4:] == ["--audit"])
