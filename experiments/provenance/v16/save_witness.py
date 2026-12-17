"""Post-hoc bounded search on the unchanged transition relation for timed-out upload checks."""

import argparse
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paired import get
from scan import digest, require, write


def one(args, case):
    mode, key = case
    wd = args.root / mode / key
    target = args.output / (mode + "-" + key)
    target.mkdir()
    m = get(wd / "model.smv.map.json")
    resolved = {k for r in m["upload_presence"] for k in r["objects"]}
    if not resolved:
        return {"key": key, "mode": mode, "status": "outside"}
    q = args.root / (mode + "-retry") / key / "q.smv"
    require(get(q.parent / "row.json")["model"] == digest(q), key)
    # Keep the large single case in the denominator. Record separately why no new
    # claim is made if the extra search exceeds its declared size budget.
    if q.stat().st_size > args.size_limit:
        return {"key": key, "mode": mode, "status": "size-limit", "model": digest(q)}
    (target / "q.smv").write_bytes(q.read_bytes())
    jobs = m["ir"]["jobs"]
    # The sum of step counts is a heuristic bound, never an absence proof.
    k = min(180, sum(1 + len(j["steps"]) for j in jobs))
    req = f"""read_model -i q.smv
go_bmc
echo CHECKSAVE
check_ltlspec_bmc_onepb -p "G !v16_saved" -k {k} -l X
echo COMPLETESAVE
quit
"""
    (target / "commands").write_text(req)
    log = target / "result.log"
    status = "unknown"
    with log.open("xb") as output:
        try:
            rc = subprocess.run(
                ["NuSMV", "-int"],
                input=req.encode(),
                cwd=target,
                check=False,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=args.timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    first = None
    if rc == 0:
        raw = log.read_text(errors="replace").replace("NuSMV > ", "")
        require(
            not re.search(
                r"error|aborting|not well typed|undefined|unknown command",
                raw,
                re.IGNORECASE,
            ),
            "solver diagnostic",
        )
        require(
            raw.count("CHECKSAVE") == 1 and raw.count("COMPLETESAVE") == 1, "markers"
        )
        block = raw.split("CHECKSAVE")[1].split("COMPLETESAVE")[0]
        answers = re.findall(r"-- specification\s+G !v16_saved\s+is false", block)
        if answers:
            data = re.split(r"-> State: 1\.(\d+) <-", block)
            require(len(answers) == 1 and len(data) == 1 + 2 * (k + 1), "full witness")
            state = {}
            for pos in range(k + 1):
                require(int(data[2 * pos + 1]) == pos + 1, "step number")
                values = data[2 * pos + 2].split("-> Input:")[0]
                state.update(re.findall(r"^ +(\w+) = (\w+) *$", values, re.MULTILINE))
                present = [o for o in resolved if state[o] == "TRUE"]
                if present and first is None:
                    require(pos > 0, "initial inventory")
                    for obj in present:
                        [site] = [
                            r for r in m["upload_presence"] if obj in r["objects"]
                        ]
                        require(
                            state[f"outcome_j{site['job']}_s{site['step']}"]
                            == "v73756363657373",
                            "wrong outcome",
                        )
                    first = pos
            require(first, "no resolved upload")
            status = "reach"
    result = {
        "key": key,
        "mode": mode,
        "status": status,
        "bound": k,
        "exit": rc,
        "steps": first,
        "model": digest(q),
        "log": digest(log),
    }
    write(target / "row.json", result)
    print(key, mode, status, first, flush=True)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--timeout", type=int, default=75)
    p.add_argument("--size-limit", type=int, default=12_000_000)
    args = p.parse_args()
    args.output.mkdir()
    cases = sorted(
        [
            (mode, r["key"])
            for mode in ["watch", "strict"]
            for r in get(args.root / (mode + "-retry") / "all.json")
            if r["answers"]["saved"] == "unknown"
        ],
        key=lambda x: x[1],
    )
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda r: one(args, r), cases))
    print(Counter(r["status"] for r in rows))
    write(args.output / "all.json", rows)


if __name__ == "__main__":
    main()
