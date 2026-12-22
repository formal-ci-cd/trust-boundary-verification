"""Do not replace the initial 3600 s censoring result."""

import argparse
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v194"))
from factor import PINS, build, design, need, parse_results, read, record, sha, trial
from scaling189 import inspect

LIMIT = 12600


def one(base, d, b, k, entry, prior, audit, end):
    old = base / k
    props, control = build(old, b, entry, True, None)
    need(
        control["totality"] == "total"
        and all(prior[t] == x for t, x in control.items()),
        "binding",
    )
    need(
        inspect(old, "full", props, 3600, True, None) == prior["full"]
        and prior["full"]["status"] == "timeout",
        "first run",
    )
    wd = d / k
    if not audit:
        wd.mkdir()
    cmd = ["NuSMV", "-dynamic", "-dcx", str((old / "all.smv").resolve())]
    meta = trial(wd, cmd, "full", LIMIT, audit, end)
    obs = parse_results(meta, (wd / "full.log").read_text(errors="replace"), props)
    obs["probe"] = control["probe"]
    obs["prior_log"] = prior["full"]["log"]
    obs["mismatch"] = obs["status"] == "ok" and obs["answers"] != entry["expected"]
    record(wd / "row.json", obs, audit)
    return obs


def main(a):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    p = a.previous
    pin, sizes = PINS["long"]
    info = read(p / "metadata.json")
    need(info["limit"] == 3600 and info["pin"] == pin == sha(p / "plan.json"), "pin")
    need(
        info["binary"] == sha(a.binary.resolve())
        and info["solver"] == sha(Path(shutil.which("NuSMV"))),
        "tools",
    )
    data = design(sizes)
    need(read(p / "plan.json") == data, "design")
    rows = read(p / "results.json")
    need(rows == {k: read(p / k / "row.json") for k in data}, "ledger")
    keys = [k for k, r in rows.items() if r["full"]["status"] == "timeout"]
    need(0 < len(keys) <= 30, "number of trials")
    if not a.audit:
        need(a.end and time.time() + LIMIT + 120 < a.end, "wall time")
        a.dest.mkdir()
    record(
        a.dest / "plan.json",
        {
            "keys": keys,
            "limit": LIMIT,
            **{n: info[n] for n in ["pin", "solver", "binary"]},
        },
        a.audit,
    )
    print("retrying", len(keys), flush=True)
    result = {}
    with ThreadPoolExecutor(len(keys)) as pool:
        futures = {
            pool.submit(
                one, p, a.dest, a.binary.resolve(), k, data[k], rows[k], a.audit, a.end
            ): k
            for k in keys
        }
        for future in as_completed(futures):
            k = futures[future]
            r = future.result()
            result[k] = r
            if not a.audit:
                print(k, r["status"], r["ms"], r["mismatch"], flush=True)
    record(a.dest / "results.json", result, a.audit)
    print(
        len(result),
        "checked",
        sum(r["status"] == "ok" for r in result.values()),
        "answered",
        sum(r["mismatch"] for r in result.values()),
        "mismatch",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ["previous", "dest", "binary"]:
        parser.add_argument(key, type=Path)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--end", type=int)
    main(parser.parse_args())
