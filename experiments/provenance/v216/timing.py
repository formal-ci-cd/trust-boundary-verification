"""Time two static variable orders without changing the formula or model."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from order216 import V, read, rearrange, require, selected, sha

sys.path.insert(0, str(V / "v194"))
from factor import parse_results, record, trial
from scaling189 import named


def stage(base, wd, k, r, audit):
    m, labels = selected(base, r)
    if not audit:
        wd.mkdir()
        shutil.copyfile(base / "queries.smv", wd / "queries.smv")
    require(sha((wd / "queries.smv").read_bytes()) == r["probes"]["queries"], "file")

    def encoded(name, flag):
        raw = wd / (name + ".ord")
        cmd = wd / (name + ".cmd")
        log = wd / (name + ".log")
        rec = wd / (name + ".json")
        request = f"read_model -i queries.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o {name}.ord\nquit -x\n".encode()
        argv = ["NuSMV", "-df", "-dcx", *flag, "-int"]
        if not audit:
            cmd.write_bytes(request)
            record(
                rec, {"argv": argv, **named.run_process(argv, wd, log, cmd, 40)}, False
            )
        x = read(rec)
        require(
            x["argv"] == argv
            and x["exit"] == 0
            and not x["timeout"]
            and cmd.read_bytes() == request
            and sha(log.read_bytes()) == x["log"],
            "order",
        )
        require(
            not re.search(
                r"\b(error|fatal|undefined|unknown command|unknown variable)\b",
                log.read_text(),
                re.IGNORECASE,
            ),
            "rejection",
        )
        return raw.read_text().splitlines()

    old = encoded("old", [])
    blob = ("\n".join(rearrange(old, m)) + "\n").encode()
    if not audit:
        (wd / "byjob.ord").write_bytes(blob)
    require((wd / "byjob.ord").read_bytes() == blob, "order input")
    new = encoded("new", ["-i", "byjob.ord"])
    require(new == rearrange(old, m), "readback")
    return labels, {
        "bits": len(old),
        "old": sha((wd / "old.ord").read_bytes()),
        "order_hash": sha(blob),
        "probe": r["probes"]["queries"],
    }


def solve(wd, mode, labels, audit, end):
    flags = {
        "plain": [],
        "grouped": ["-i", "byjob.ord"],
        "dynamic": ["-i", "byjob.ord", "-dynamic"],
        "dynamic_coi": ["-i", "byjob.ord", "-dynamic", "-coi"],
    }[mode]
    cmd = ["NuSMV", "-df", "-dcx", *flags, "queries.smv"]
    rec = trial(wd, cmd, mode, 900, audit, end)
    body = (wd / (mode + ".log")).read_text(errors="replace")
    v = parse_results(rec, body, labels)
    v.update(exit=rec["exit"], timeout=rec["timeout"])
    return v


def main(small, big, d, end, audit, pilot, *, modes=("plain", "grouped")):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        require(time.time() + 1910 < end, "budget")
        d.mkdir()
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    labels = {}
    rows = {}
    for parent in (small, big):
        require(solver == read(parent / "metadata.json")["solver"], "solver")
        for k, r in sorted(read(parent / "rows.json").items()):
            if int(k[:2]) < 10 or (pilot and not k.startswith("10-")):
                continue
            labels[k], rows[k] = stage(parent / k, d / k, k, r, audit)
    require(len(rows) == (2 if pilot else 16), "panel")
    with ThreadPoolExecutor(16) as pool:
        poolmap = {
            pool.submit(solve, d / k, mode, labels[k], audit, end): (k, mode)
            for k in sorted(rows, reverse=True)
            for mode in modes
        }
        for task in as_completed(poolmap):
            k, mode = poolmap[task]
            obs = task.result()
            require(mode not in rows[k], "duplicate timing key")
            rows[k][mode] = obs
            if not audit:
                print(k, mode, obs["status"], obs["ms"], obs["rss"], flush=True)
    dest = d / "results.json"
    if audit:
        # Before order_hash was separated, the v216 timing replaced the
        # digest field. stage() has just verified every byte and readback.
        saved = read(dest)
        require(rows.keys() == saved.keys(), "panel")
        for k, r in saved.items():
            if "order_hash" not in r:
                r["order_hash"] = (
                    r.pop("grouped")
                    if "dynamic" in r
                    else sha((d / k / "byjob.ord").read_bytes())
                )
        require(saved == rows, "results audit")
    else:
        record(dest, rows, False)
    print(
        len(rows),
        sum(v[m]["status"] == "ok" for v in rows.values() for m in modes),
    )


if __name__ == "__main__":
    main(
        *map(Path, sys.argv[1:4]),
        int(sys.argv[4]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
