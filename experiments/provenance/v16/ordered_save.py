"""Last two development controls: conjoin input restrictions only, certify positive prefixes."""

import argparse
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paired import get
from scan import digest, require, write


def trial(args, key):
    wd = args.out / key
    wd.mkdir()
    source = args.root / "strict" / key
    m = get(source / "model.smv.map.json")
    jobs = m["ir"]["jobs"]
    order = []

    def visit(n):
        if n in order:
            return
        for i, j in enumerate(jobs):
            if j["run"] == jobs[n]["run"] and j["id"] in jobs[n]["needs"]:
                visit(i)
        order.append(n)

    visit(0)
    targets = [s for s in m["upload_presence"] if s["job"] == 0 and s["objects"]]
    goal = min(targets, key=lambda x: x["step"])
    [obj] = goal["objects"]
    require(re.fullmatch("object_[0-9]+", obj), "object")
    text = (source / "model.smv").read_text()
    domain = {
        int(j): len(v.split(",")) - 4
        for j, v in re.findall(r"^  pc_j(\d+) : \{([^}]+)\};", text, re.MULTILINE)
    }
    depth = sum(domain[n] for n in order[:-1]) + goal["step"] + 2
    guards = "".join(
        f" !(pc_j{n} in {{done, failed, skipped, cancelled}}) : {n + 1};" for n in order
    )
    extra = (
        "\nTRANS operation_success\nTRANS cancel_job = 0\nTRANS actor = case"
        + guards
        + " TRUE : 0; esac\n"
    )
    # Literal byte prefix. No guard is deleted, no DEFINE specialised, no order assumed on replay.
    dest = wd / "ordered.smv"
    dest.write_text(text + extra)
    require(
        dest.read_bytes() == (source / "model.smv").read_bytes() + extra.encode(),
        "prefix",
    )
    req = f"""read_model -i ordered.smv
go_bmc
echo V16BEGIN
check_ltlspec_bmc_onepb -p "G !{obj}" -k {depth} -l X
echo V16END
quit
"""
    (wd / "commands").write_text(req)
    log = wd / "nu.log"
    with log.open("xb") as f:
        try:
            status = subprocess.run(
                ["NuSMV", "-int"],
                input=req.encode(),
                cwd=wd,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=args.timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            status = "timeout"
    row = {
        "key": key,
        "bound": depth,
        "model": digest(source / "model.smv"),
        "observed": obj,
        "query": digest(dest),
        "status": status,
        "result": "unknown",
        "log": digest(log),
    }
    if not status:
        raw = log.read_text(errors="replace")
        require(
            not re.search(
                "error|aborting|undefined|unknown command|not well typed",
                raw,
                re.IGNORECASE,
            )
            and raw.count("V16BEGIN") == raw.count("V16END") == 1,
            "diagnostics",
        )
        if re.search(r"-- specification\s+G !" + obj + r"\s+is false", raw):
            states = re.split(r"-> State: 1\.(\d+) <-", raw)
            require(len(states) == 1 + 2 * (depth + 1), "complete prefix")
            state = {}
            for i in range(depth + 1):
                require(int(states[2 * i + 1]) == i + 1, "state order")
                part = states[2 * i + 2].split("-> Input:")[0]
                state.update(re.findall(r"^ +(\w+) = (\w+) *$", part, re.MULTILINE))
                if state[obj] == "TRUE":
                    require(
                        i > 0
                        and state[f"outcome_j0_s{goal['step']}"] == "v73756363657373",
                        "missing upload",
                    )
                    row.update(result="reach", steps=i)
                    break
            require(row["result"] == "reach", "empty")
    write(wd / "row.json", row)
    print(key, status, row["result"], depth, flush=True)
    return row


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--timeout", type=int, default=900)
    args = p.parse_args()
    args.out.mkdir()
    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(lambda k: trial(args, k), ["confirm-406", "dev-238"]))
    write(args.out / "all.json", rows)
