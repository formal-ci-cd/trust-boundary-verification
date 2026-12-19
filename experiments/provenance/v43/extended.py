"""Replay previously pinned, closed synthetic models on the Linux worker."""

import argparse
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v38"))
from free import TERMS, assess, digest, named, read, require, window, write

SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
SIZE = (8, 16, 32)
DIRECTIONS = ("forward", "backward", "forward-backward")
EXPECTED = dict.fromkeys(TERMS, "reach")
PINS = read(V / "v38/results.json")["records"]
FORWARD = read(V / "v39/results.json")["records"]
BACK = read(V / "v31/models.json")["per-edge-8"]


def trial(a, pair):
    size, method = pair
    key = f"per-edge-{size}"
    src = a.source / "first" / key / "free" / ("sat" if method == "sat" else "backward")
    base = a.source / "sources" / key / "free/model.smv"
    terms = read(src / "row.json")["terms"]
    model = src / "q.smv"
    text = (src / "commands").read_text()
    prior = PINS[f"first/{key}/free/sat"]
    require(prior["model"] == digest(model) and prior["answers"] == EXPECTED, "model")
    require(PINS[f"first/{key}/free/backward"]["model"] == digest(model), "bdd")
    require(
        model.read_text()
        == base.read_text()
        + "\nDEFINE\n"
        + "".join(f"  v16_{k} := {terms[k]};\n" for k in TERMS),
        "terms",
    )
    if method in ("sat", "backward"):
        pin = BACK[method]
    else:
        old = FORWARD[f"initial/{key}/{method}"]
        pin = old["commands"]
        require(old["model"] == digest(model), "direction")
        text = text.replace("check_invar -s backward ", f"check_invar -s {method} ")
    limit = 120 if method == "sat" or size == 1 else 16200
    d = a.dest / key / method
    cmd = d / "commands"
    log = d / "result.log"
    if not a.audit:
        d.mkdir(parents=True)
        shutil.copyfile(model, d / "q.smv")
        cmd.write_text(text)
    require(
        digest(cmd) == pin
        and cmd.read_text() == text
        and digest(d / "q.smv") == digest(model),
        "recipe",
    )
    if not a.audit:
        print("start", size, method, limit, flush=True)
        info = named.run_process(["NuSMV", "-int"], d, log, cmd, limit)
        answers = named.decode(
            log.read_text(errors="replace"), TERMS, info["exit"] or info["timeout"]
        )
        info.update(
            model=digest(model),
            base=digest(base),
            terms=terms,
            commands=pin,
            answers=answers,
        )
        write(d / "row.json", info)
    info = read(d / "row.json")
    answers = assess.verify_direct(d, base, terms, True)
    if info["timeout"]:
        require(
            info["elapsed_ms"] >= limit * 1000 - 30
            and set(answers.values()) == {"unknown"},
            "timeout",
        )
    status = (
        "timeout"
        if info["timeout"]
        else "error"
        if info["exit"]
        else "unknown"
        if "unknown" in answers.values()
        else "match"
        if answers == EXPECTED
        else "different"
    )
    print("finish", size, method, status, info["elapsed_ms"], flush=True)
    return {**info, "status": status, "limit_seconds": limit, "stage": window(d)}


def main(a):
    require(digest(Path(shutil.which("NuSMV"))) == SOLVER, "worker solver")
    if not a.audit:
        a.dest.mkdir()
    rows = {}
    controls = [(n, "sat") for n in (1, *SIZE)] + [(1, m) for m in DIRECTIONS]
    trials = [(n, m) for n in SIZE for m in DIRECTIONS]
    for work in (controls, trials):
        with ThreadPoolExecutor(len(work)) as pool:
            for pair, result in zip(
                work, pool.map(lambda p: trial(a, p), work), strict=True
            ):
                if work is controls:
                    require(result["status"] == "match", "control " + str(pair))
                rows["%d/%s" % pair] = result
    report = {"solver": SOLVER, "rows": rows}
    if not a.audit:
        write(a.dest / "results.json", report)
    require(read(a.dest / "results.json") == report, "recheck")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
