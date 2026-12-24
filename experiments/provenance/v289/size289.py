"""Report state counts for the identical transition systems from v276."""

import math
import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v276"))
from run276 import PIN, design, dump, frozen, read, require, run_process, sha


def one(k, d, base, r, end, audit):
    path = base / k
    loc = d / k
    if not audit:
        loc.mkdir()
    probe = (path / "probe.smv").read_bytes()
    model = (path / "pair.smv").read_bytes()
    order = (path / "byjob.ord").read_bytes()
    require(
        sha(probe) == r["probe"]
        and sha(model) == r["model"]
        and sha(order) == r["order"],
        k,
    )
    core, sep, queries = probe.partition(b"CTLSPEC FALSE;\n")
    require(
        sep
        and model.partition(b"CTLSPEC NAME ")[0] == core
        and len(queries.splitlines()) == 9
        and all(t.startswith(b"CTLSPEC ") for t in queries.splitlines()),
        "core",
    )
    cmd = ["NuSMV", "-ctt", "-dcx", "-r", "-i", "byjob.ord", "size.smv"]
    meta = loc / "results.json"
    log = loc / "size.log"
    if not audit:
        (loc / "size.smv").write_bytes(core + sep)
        (loc / "byjob.ord").write_bytes(order)
        limit = max(0, int(end - time.time()))
        out = {"args": cmd, "limit": limit, "core": sha(core)}
        if limit:
            out.update(run_process(cmd, loc, log, limit=limit))
        dump(meta, out)
    x = read(meta.read_bytes())
    require(
        (loc / "size.smv").read_bytes() == core + sep
        and (loc / "byjob.ord").read_bytes() == order
        and x["args"] == cmd
        and x["core"] == sha(core),
        k,
    )
    if not x["limit"]:
        require(not log.exists(), k)
        return {**x, "unknown": "not-started"}
    require(sha(log.read_bytes()) == x["log"], k)
    if x["timeout"] or x["exit"]:
        return {**x, "unknown": "timeout" if x["timeout"] else "execution"}
    t = log.read_text(errors="replace")
    try:
        require(
            "No deadlock state exists" in t
            and not re.search(
                r"\b(error|undefined|fatal|aborting)\b", t, re.IGNORECASE
            ),
            "diagnostics",
        )
        require(
            re.findall(
                r"^-- specification (.+?)\s+is (true|false)\s*$", t, re.MULTILINE
            )
            == [("FALSE", "false")],
            "initial",
        )
        [diameter] = re.findall(r"^system diameter:\s*(\d+)", t, re.MULTILINE)
        [states] = re.findall(r"^reachable states:\s*([0-9.eE+\-]+)\s", t, re.MULTILINE)
        require(math.isfinite(float(states)) and float(states) >= 1, "states")
        return {**x, "states": states, "diameter": int(diameter)}
    except ValueError as e:
        return {**x, "unknown": str(e)}


def main(d, base, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    prev = read((V / "v276/results.json").read_bytes())
    ref = design()
    solver = Path(shutil.which("NuSMV"))
    require(
        prev["pin"] == sha(frozen(ref)) == PIN
        and prev["rows"].keys() == ref.keys()
        and sha(solver.read_bytes()) == prev["meta"]["solver"],
        "plan",
    )
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(16) as pool:
        todo = {
            pool.submit(one, k, d, base, prev["rows"][k], end, audit): k
            for k in sorted(ref, reverse=True)
        }
        for j in as_completed(todo):
            k = todo[j]
            x = rows[k] = j.result()
            print(
                k,
                x.get("states"),
                x.get("diameter"),
                x.get("unknown", "ok"),
                flush=True,
            )
    p = d / "summary.json"
    if not audit:
        dump(p, rows)
    require(
        read(p.read_bytes()) == rows
        and sha(solver.read_bytes()) == prev["meta"]["solver"],
        "summary",
    )
    print("reported", sum("states" in r for r in rows.values()), "of", len(rows))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
