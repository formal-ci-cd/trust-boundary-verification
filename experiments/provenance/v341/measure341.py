"""Run only the initial-domain control and state count for pre-existing, pinned inputs."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path("experiments/provenance/v316").resolve()))
from scale316 import dump, order, read, require, run_process, sha

PIN = "d56206144573dccffdd511884b8b26f12a89b6222bbc2f88cc719394eab1aa36"
LIMIT = 43200
SPACE = 3 << 30
CMD = ["NuSMV", "-ctt", "-dcx", "-r", "-i", "byjob.ord", "size.smv"]


def plan():
    raw = Path(__file__).with_name("forecast.json").read_bytes()
    require(sha(raw) == PIN, "registration")
    return read(raw)


def extract(t):
    require(
        "No deadlock state exists" in t
        and not re.search(
            r"\b(error|undefined|fatal|aborting|failure|out of memory)\b",
            t,
            re.IGNORECASE,
        ),
        "diagnostics",
    )
    require(
        re.findall(r"^-- specification (.+?)\s+is (true|false)\s*$", t, re.MULTILINE)
        == [("FALSE", "false")],
        "initial",
    )
    [diameter] = re.findall(r"^system diameter:\s*(\d+)", t, re.MULTILINE)
    [states] = re.findall(
        r"^reachable states:\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s", t, re.MULTILINE
    )
    return {"states": states, "diameter": int(diameter)}


def one(prev, out, r, audit):
    require(
        all(sha((prev / f).read_bytes()) == v for f, v in r["hashes"].items()), "inputs"
    )
    smv = (prev / "pair.smv").read_bytes()
    mapping = (prev / "pair.smv.map.json").read_bytes()
    require(sha(smv) == r["model"] and sha(mapping) == r["mapping"], "identity")
    core, marker, tail = smv.partition(b"CTLSPEC NAME ")
    require(
        marker
        and all(line.startswith(marker) for line in (marker + tail).splitlines())
        and not re.search(
            rb"^(?:CTLSPEC|LTLSPEC|SPEC|INVARSPEC|COMPUTE)\b", core, re.MULTILINE
        ),
        "specs",
    )
    path = prev / "questions" if r["pool"] == "small" else prev
    require(order(path, read(mapping), True, False) == ["-i", "byjob.ord"], "order")
    bits = (path / "byjob.ord").read_bytes()
    require(r["order"] in (None, sha(bits)), "order pin")
    probe = core + b"CTLSPEC FALSE;\n"
    model, byjob, log, stats = [
        out / name for name in ("size.smv", "byjob.ord", "count.log", "run.json")
    ]
    if not audit:
        out.mkdir()
        model.write_bytes(probe)
        byjob.write_bytes(bits)
        dump(stats, run_process(CMD, out, log, limit=LIMIT))
    rec = read(stats.read_bytes())
    raw = log.read_bytes()
    require(
        sha(raw) == rec["log"]
        and model.read_bytes() == probe
        and bits == byjob.read_bytes(),
        "replay",
    )
    result = {**rec, "core": sha(core), "probe": sha(probe), "order": sha(bits)}
    if rec["timeout"] or rec["exit"]:
        return {**result, "unknown": "timeout" if rec["timeout"] else "execution"}
    try:
        return {**result, **extract(raw.decode())}
    except ValueError:
        return {**result, "unknown": "response"}


def run(pool, base, dest, audit):
    require(pool in ("small", "large"), "pool")
    resource.setrlimit(resource.RLIMIT_AS, (SPACE, SPACE))
    fixed = plan()
    binary = Path(shutil.which("NuSMV"))
    require(sha(binary.read_bytes()) == fixed["solver"], "solver identity")
    cases = {k: r for k, r in fixed["rows"].items() if r["pool"] == pool}
    require(len(cases) == (26 if pool == "small" else 20), "inventory")
    if not audit:
        dest.mkdir()
    rows = {}
    with ThreadPoolExecutor(max_workers=2) as workers:
        todo = {
            workers.submit(one, base / k, dest / k, r, audit): k
            for k, r in sorted(cases.items())
        }
        for task in as_completed(todo):
            k = todo[task]
            rec = rows[k] = task.result()
            print(
                k,
                rec.get("states", rec.get("unknown")),
                rec.get("diameter"),
                rec["elapsed_ms"],
                flush=True,
            )
    require(sha(binary.read_bytes()) == fixed["solver"], "solver changed")
    data = {
        "pool": pool,
        "pin": PIN,
        "limit": LIMIT,
        "space": SPACE,
        "solver": fixed["solver"],
        "command": CMD,
        "rows": rows,
    }
    out = dest / "results.json"
    if not audit:
        dump(out, data)
    require(read(out.read_bytes()) == data, "results")


if __name__ == "__main__":
    run(
        sys.argv[1],
        Path(sys.argv[2]).resolve(),
        Path(sys.argv[3]).resolve(),
        "--audit" in sys.argv,
    )
