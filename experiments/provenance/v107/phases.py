"""Markers on the exact frozen models. This is a separate measurement."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, re, time, argparse, resource

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v102"))
from longstages import require, check_solver, read, emit, digest, design99
from joint import named


def probe(s, d, k, with_fsm, archive, audit):
    m = s / "models" / k / "pair.smv"
    require(
        digest(m) == archive[k]["model"]
        and digest(m.with_suffix(".smv.map.json")) == archive[k]["mapping"],
        "hash",
    )
    ops = dict(load="read_model -i " + str(m.resolve()), go="go")
    if with_fsm:
        ops["totality"] = "check_fsm"
    ops["ctl"] = 'check_ctlspec -p "AG !pr_placement"'
    recipe = (
        "".join(f"echo BEGIN107_{n}\n{op}\necho END107_{n}\n" for n, op in ops.items())
        + "quit -x\n"
    )
    cmd = d / "probe.cmd"
    log = d / "probe.log"
    args = ["NuSMV", "-dynamic", "-int"]
    if not audit:
        d.mkdir()
        cmd.write_text(recipe)
        status = named.run_process(args, d, log, cmd, 1200)
        emit(
            d / "raw.json",
            dict(args=args, model=digest(m), command=digest(cmd), **status),
        )
    row = read(d / "raw.json")
    require(
        row["args"] == args
        and digest(m) == row["model"]
        and digest(cmd) == row["command"]
        and cmd.read_text() == recipe
        and digest(log) == row["log"],
        "record",
    )
    text = log.read_text(errors="replace")
    names = [tag + "107_" + n for n in ops for tag in ("BEGIN", "END")]
    seen = re.findall(r"(?:BEGIN|END)107_\w+", text)
    require(names[: len(seen)] == seen, "misordered")
    total = "No deadlock state exists" in text
    if re.search(
        r"(?im)\b(?:unknown command|syntax error|aborting|fatal|type error|undefined)\b",
        text,
    ):
        stage = "error"
    elif row["timeout"]:
        stage = "timeout-" + (seen[-1] if seen else "unmarked")
    elif row["exit"] or seen != names or (with_fsm and not total):
        stage = "invalid"
    elif not re.search(r"-- specification AG !pr_placement\s+is (true|false)", text):
        stage = "no-reply"
    else:
        stage = "completed"
    return dict(stage=stage, deadlock_free=total, ms=row["elapsed_ms"], log=row["log"])


def run(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    s = a.source
    require(
        digest(s / "models/rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "pinned",
    )
    archive = read(s / "models/rows.json")
    keys = [k for k, (f, r) in design99() if len(set(r["store"] + r["take"])) == 1]
    require(len(keys) == 12, "shape")
    d = a.root / a.mode
    if not a.audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(12) as pool:
        work = {
            pool.submit(probe, s, d / k, k, a.mode == "full", archive, a.audit): k
            for k in keys
        }
        for f in as_completed(work):
            k = work[f]
            rows[k] = f.result()
            print(time.strftime("%X"), k, rows[k]["stage"], flush=True)
    emit(d / "rows.json", rows)
    print(Counter(v["stage"] for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("mode", choices=["full", "skip"])
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
