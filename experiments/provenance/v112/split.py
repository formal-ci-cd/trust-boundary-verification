"""Staged backward invariants on the original, non-projected models only."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, resource, threading, time, argparse, re

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v111"))
from totality import read, emit, require, digest, check_solver, named, reduce_model
from stages import NAMES


def run(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    s = a.archive / "stage102"
    require(
        digest(s / "models/rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "cohort",
    )
    records = read(s / "models/rows.json")
    d = a.root / "grid"
    if not a.audit:
        d.mkdir(parents=True)

    def one(k):
        src = s / "models" / k / "pair.smv"
        j = src.with_suffix(".smv.map.json")
        meta = read(j)
        require(
            records[k] == dict(model=digest(src), mapping=digest(j))
            and all(meta["properties"]["no_" + n] == "AG !" + n for n in NAMES),
            "archive",
        )
        require(
            not re.search(
                r"(?m)^\s*(?:FAIRNESS|JUSTICE|COMPASSION)\b", src.read_text()
            ),
            "fairness",
        )
        folder = d / k
        recipe = f"read_model -i {src.resolve()}\ngo\ndynamic_var_ordering -e sift\n"
        for i, n in enumerate(NAMES):
            recipe += f'echo START112_{i}\ncheck_invar -s backward -p "!{n}"\necho STOP112_{i}\n'
        recipe += "quit -x\n"
        args = ["NuSMV", "-int"]
        cmd = folder / "commands"
        log = folder / "nusmv.log"
        if not a.audit:
            folder.mkdir()
            cmd.write_text(recipe)
            raw = named.run_process(args, folder, log, cmd, 1200)
            emit(
                folder / "raw.json",
                dict(cmd=digest(cmd), args=args, smv=digest(src), **raw),
            )
        r = read(folder / "raw.json")
        require(
            r["smv"] == digest(src)
            and digest(cmd) == r["cmd"]
            and cmd.read_text() == recipe
            and r["args"] == args
            and digest(log) == r["log"],
            "commands",
        )
        text = log.read_text(errors="replace")
        answers = ["unknown"] * 4
        if (
            not r["timeout"]
            and not r["exit"]
            and not re.search(
                r"(?im)\b(?:unknown command|aborting|type error|syntax error|undefined|fatal)\b",
                text,
            )
        ):
            marks = re.findall(r"(?:START|STOP)112_\d+", text)
            require(
                marks == [f"{p}112_{i}" for i in range(4) for p in ("START", "STOP")],
                "windows",
            )
            for i, n in enumerate(NAMES):
                block = text.split(f"START112_{i}")[1].split(f"STOP112_{i}")[0]
                [v] = re.findall(
                    r"^\s*(?:NuSMV >\s*)?-- invariant !"
                    + n
                    + r"\s+is (true|false)\s*$",
                    block,
                    re.M,
                )
                answers[i] = {"true": "unreachable", "false": "reach"}[v]
        return dict(
            answers=answers,
            timeout=r["timeout"],
            ms=r["elapsed_ms"],
            rss=r["rss_bytes"],
            log=r["log"],
        )

    keys = sorted(
        records, key=lambda k: -(s / "models" / k / "pair.smv").stat().st_size
    )
    rows = {}
    with ThreadPoolExecutor(36) as pool:
        tasks = {pool.submit(one, k): k for k in keys}
        for i, f in enumerate(as_completed(tasks), 1):
            rows[tasks[f]] = f.result()
            if i % 4 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(v["answers"][2] for v in rows.values()),
                    flush=True,
                )
    emit(d / "rows.json", rows)
    print(Counter(v["answers"][2] for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("archive", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
