"""Try shorter horizons on the original model. Failure to find a prefix proves nothing."""

import argparse
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paired import get
from scan import digest, require, write


def horizons(m):
    jobs = m["ir"]["jobs"]
    sites = m["upload_presence"]

    def cost(row):
        deps = set()

        def visit(j):
            for t, other in enumerate(jobs):
                if (
                    other["run"] == jobs[j]["run"]
                    and other["id"] in jobs[j]["needs"]
                    and t not in deps
                ):
                    deps.add(t)
                    visit(t)

        visit(row["job"])
        return row["step"] + 2 + sum(1 + len(jobs[t]["steps"]) for t in deps)

    return sorted({cost(a) for a in sites if a["objects"]})[:3]


def attempt(root, dest, mode, key, timeout):
    src = root / (mode + "-retry") / key
    m = get(root / mode / key / "model.smv.map.json")
    q = src / "q.smv"
    require(digest(q) == get(src / "row.json")["model"], "request drift")
    trial = {
        "mode": mode,
        "key": key,
        "status": "unknown",
        "model": digest(q),
        "tries": [],
    }
    directory = dest / (mode + "-" + key)
    directory.mkdir()
    applicable = {
        o: (r["job"], r["step"]) for r in m["upload_presence"] for o in r["objects"]
    }
    for depth in horizons(m):
        wd = directory / str(depth)
        wd.mkdir()
        (wd / "q.smv").symlink_to(q.resolve())
        request = f"""read_model -i q.smv
go_bmc
echo BEFORE
check_ltlspec_bmc_onepb -p "G !v16_saved" -k {depth} -l X
echo AFTER
quit
"""
        (wd / "commands").write_text(request)
        log = wd / "solver.log"
        with log.open("xb") as out:
            try:
                status = subprocess.run(
                    ["NuSMV", "-int"],
                    check=False,
                    cwd=wd,
                    input=request.encode(),
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                ).returncode
            except subprocess.TimeoutExpired:
                status = "timeout"
        trial["tries"].append({"depth": depth, "status": status, "log": digest(log)})
        if status:
            break
        raw = log.read_text(errors="replace").replace("NuSMV > ", "")
        require(
            not re.search(
                r"error|aborting|not well typed|undefined|unknown command",
                raw,
                re.IGNORECASE,
            )
            and raw.count("BEFORE") == raw.count("AFTER") == 1,
            "solver diagnostic",
        )
        section = raw.split("BEFORE")[1].split("AFTER")[0]
        if not re.search(r"-- specification\s+G !v16_saved\s+is false", section):
            continue
        states = re.split(r"-> State: 1\.(\d+) <-", section)
        require(len(states) == 1 + 2 * (depth + 1), "truncated trace")
        state = {}
        for n in range(depth + 1):
            require(int(states[2 * n + 1]) == n + 1, "state gap")
            block = states[2 * n + 2].split("-> Input:")[0]
            state.update(re.findall(r"^ +(\w+) = (\w+) *$", block, re.MULTILINE))
            objects = [obj for obj in applicable if state[obj] == "TRUE"]
            if objects:
                require(n > 0, "initial")
                for obj in objects:
                    j, s = applicable[obj]
                    require(state[f"outcome_j{j}_s{s}"] == "v73756363657373", "outcome")
                trial["status"] = "reach"
                trial["steps"] = n
                break
        require(trial["status"] == "reach", "no witness")
        break
    print(key, mode, trial["status"], flush=True)
    write(directory / "row.json", trial)
    return trial


def main(args):
    cases = [
        (r["mode"], r["key"])
        for r in get(args.root / "complement/all.json")
        if r["status"] in ("unknown", "size-limit")
    ]
    args.output.mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(
            pool.map(lambda c: attempt(args.root, args.output, *c, args.timeout), cases)
        )
    write(args.output / "all.json", rows)
    print(Counter(r["status"] for r in rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timeout", type=int, default=360)
    p.add_argument("--workers", type=int, default=3)
    main(p.parse_args())
