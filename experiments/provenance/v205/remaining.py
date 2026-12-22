"""Only the fixed three censored synthetic probes; do not replace prior results."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v194"), str(V / "v165")]
from factor import PINS, build, design, need, parse_results, read, record, sha, trial
from trace165 import witness


def one(k, detail, source, base, root, b, entry, saved, audit, deadline):
    old = source / k
    props, data = build(old, b, entry, True, None)
    need(data["totality"] == "total" and saved["probe"] == data["probe"], "identity")
    label = "with" if detail else "without"
    d = root / (k + "-" + label)
    if not audit:
        d.mkdir()
    cmd = (
        ["NuSMV", "-dynamic", "-df", "-ctt"]
        + ([] if detail else ["-dcx"])
        + [str((old / "all.smv").resolve())]
    )
    r = trial(d, cmd, "ctl", 5400 if detail else 900, audit, deadline)
    body = (d / "ctl.log").read_text(errors="replace")
    obs = parse_results(r, body, props)
    obs["probe"] = data["probe"]
    obs["bytes"] = (d / "ctl.log").stat().st_size
    obs["total"] = "No deadlock state exists" in body
    if obs["status"] == "ok":
        need(
            obs["total"]
            and obs["answers"] == entry["expected"] == base[k]["df"]["answers"],
            "answer",
        )
        if detail:
            meta = read(old / "pair.smv.map.json")
            parts = re.split(r"(?m)^-- specification ", body)[1:]
            result = {}
            for slot in (0, 1):
                expr = props[4 + slot]
                [block] = [v for v in parts if v.partition("  is false")[0] == expr]
                [hit] = witness(block, meta, "p2")
                need(hit[1] == f"object_{slot}", "source")
                result[hit[1]] = hit[2:]
            obs["evidence"] = result
    record(d / "row.json", obs, audit)
    return obs


def main(source, retry, factor, d, b, deadline, audit):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    info = read(source / "metadata.json")
    rows = read(retry / "results.json")
    pin = read(retry / "plan.json")
    ref = design(PINS["long"][1])
    need(
        read(source / "plan.json") == ref
        and info["pin"] == PINS["long"][0] == pin["pin"],
        "panel",
    )
    need(
        info["binary"] == sha(b) == pin["binary"]
        and info["solver"] == sha(Path(shutil.which("NuSMV"))) == pin["solver"],
        "tools",
    )
    base = read(factor / "results.json")
    keys = [k for k, r in rows.items() if r["status"] == "timeout"]
    need(keys == ["240-split-reader", "252-both-reader", "252-split-reader"], "subset")
    if not audit:
        need(time.time() + 5500 < deadline, "deadline")
        d.mkdir()
    results = {}
    with ThreadPoolExecutor(6) as pool:
        tasks = {
            pool.submit(
                one, k, detail, source, base, d, b, ref[k], rows[k], audit, deadline
            ): (k, detail)
            for k in keys
            for detail in (False, True)
        }
        for f in as_completed(tasks):
            k, detail = tasks[f]
            obs = f.result()
            results[k + ("-with" if detail else "-without")] = obs
            print(k, detail, obs["status"], obs["ms"], obs.get("evidence"), flush=True)
    record(d / "results.json", results, audit)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:6]), int(sys.argv[6]), "--audit" in sys.argv)
