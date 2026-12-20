"""Bounded path checks on the unmodified finite synthetic scale models."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from collections import Counter
import argparse, sys, re, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v80"))
from scale import digest, read, emit, validate, require
import named

DESIGN = "fea8921e5d9f16045e52c7b4e03fa050435fa15bac6eee964eb8ea55118657b5"
MODELS = "adfd3b785cbb7456549c12174fbc59d41053f403386140ae9cd94404cf80be3d"


def decode(log, bound, m, r):
    if re.search(
        r"(?im)\b(error|aborting|undefined|not well typed|unknown command|syntax error|fatal)\b",
        log,
    ):
        return "invalid"
    if (
        len(re.findall(r"-- specification\s+G !run_pair_placement\s+is false\b", log))
        != 1
    ):
        return (
            "no-witness-at-depth"
            if re.search(
                r"-- no counterexample found with bound " + str(bound) + r"\b", log
            )
            and "-> State:" not in log
            else "unknown"
        )
    chunks = re.split(r"-> State: (\d+)\.(\d+) <-", log)
    require(
        len(set(chunks[1::3])) == 1
        and list(map(int, chunks[2::3])) == list(range(1, bound + 2)),
        "trace numbers",
    )
    [place] = m["run_pair"]["placements"]
    [member] = m["members"]
    [o] = m["objects"]
    current = {}
    states = []
    for block in chunks[3::3]:
        fields = re.findall(r"^ +(\w+) = (\S+)\s*$", block.split("-> Input:")[0], re.M)
        require(len(fields) == len(dict(fields)), "duplicate")
        current.update(fields)
        states.append(dict(current))
    k = next(i for i, s in enumerate(states) if s["run_pair_placement"] == "TRUE")
    require(
        k == r["n"] + 5 and all(s["run_pair_placement"] == "FALSE" for s in states[:k]),
        "earliest",
    )
    saved = 3 + (r["n"] if r["pos"] == "before_save" else 0)
    require(all(state[o["id"]] == "FALSE" for state in states[:saved]), "before save")
    require(
        all(
            state[o["id"]] == state[member["presence"]] == "TRUE"
            for state in states[saved:k]
        ),
        "snapshot",
    )
    require(
        states[k - 1][place["file"]] == "FALSE"
        and all(
            states[k][key] == "TRUE"
            for key in (
                place["file"],
                place["file"] + "_shared",
                place["member_receipt"],
                place["placed"],
            )
        ),
        "file",
    )
    return "witness"


def run(a):
    validate(a.binary)
    s = a.inputs
    d = a.dest
    require(
        digest(s / "design.json") == DESIGN and digest(s / "models.json") == MODELS,
        "freeze",
    )
    plan = read(s / "design.json")
    models = read(s / "models.json")
    queue = []
    for k, r in plan.items():
        if a.phase == "pilot" and r["n"] not in (0, 4):
            continue
        if a.phase == "hit" and r["expected"] != "reach":
            continue
        if a.phase == "short" and r["expected"] != "reach":
            continue
        if a.phase == "miss" and r["expected"] != "unreachable":
            continue
        for gap in (
            [0, 1]
            if a.phase == "pilot" and r["expected"] == "reach"
            else [int(a.phase == "short")]
        ):
            queue.append((k, gap))
    queue.sort(key=lambda item: -plan[item[0]]["n"])
    if a.shards > 1:
        queue = queue[a.shard :: a.shards]
    name = a.phase if a.shards == 1 else a.phase + "-" + str(a.shard)
    out = d / name
    if not a.audit:
        out.mkdir()

    def task(item):
        k, gap = item
        folder = out / (k + "-" + str(gap))
        r = plan[k]
        b = r["n"] + 5 - gap
        f = s / "models" / k / "pair.smv"
        require(
            digest(f) == models[k]["model"]
            and digest(f.with_suffix(".smv.map.json")) == models[k]["mapping"],
            "model",
        )
        script = f'read_model -i {f.resolve()}\ngo_bmc\ncheck_ltlspec_bmc_onepb -p "G !run_pair_placement" -k {b} -l X\nquit -x\n'
        cmd = folder / "commands"
        log = folder / "result.log"
        if not a.audit:
            folder.mkdir()
            cmd.write_text(script)
            info = named.run_process(["NuSMV", "-int"], folder, log, cmd, a.limit)
            emit(
                folder / "row.json",
                dict(
                    info, commands=digest(cmd), model=digest(f), bound=b, limit=a.limit
                ),
            )
        meta = read(folder / "row.json")
        require(
            meta["bound"] == b
            and meta["limit"] == a.limit
            and digest(f) == meta["model"]
            and cmd.read_text() == script
            and digest(cmd) == meta["commands"]
            and digest(log) == meta["log"],
            "inputs",
        )
        answer = (
            "timeout"
            if meta["timeout"]
            else "error"
            if meta["exit"]
            else decode(
                log.read_text(errors="replace"),
                b,
                read(f.with_suffix(".smv.map.json")),
                r,
            )
        )
        require(
            answer != "witness" or (gap == 0 and r["expected"] == "reach"), "unexpected"
        )
        return dict(answer=answer, **meta)

    results = {}
    print(name, len(queue), flush=True)
    with ThreadPoolExecutor(a.workers) as pool:
        future = {pool.submit(task, item): item for item in queue}
        for i, f in enumerate(as_completed(future), 1):
            k, gap = future[f]
            res = f.result()
            results[k + "-" + str(gap)] = res
            print(
                time.strftime("%H:%M:%S"),
                i,
                k,
                gap,
                res["answer"],
                round(res["elapsed_ms"] / 1000, 2),
                flush=True,
            )
    emit(out / "results.json", results)
    print(Counter(r["answer"] for r in results.values()), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "inputs", "dest"):
        p.add_argument(n, type=Path)
    p.add_argument("phase", choices=("pilot", "hit", "miss", "short"))
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--limit", type=int, default=900)
    run(p.parse_args())
