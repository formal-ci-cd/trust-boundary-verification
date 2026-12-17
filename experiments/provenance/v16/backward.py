"""BDD cross-check on the six non-witnesses. No schedule restrictions."""

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from checker16 import decode
from paired import get
from scan import digest, require, write


def check(args, r):
    name = r["mode"] + "-" + r["key"]
    src = args.source / name
    d = args.output / name
    d.mkdir()
    # Use the exact model already probed by SAT.
    q = src / "q.smv"
    require(digest(q) == get(src / "row.json")["model"], name)
    (d / "q.smv").write_bytes(q.read_bytes())
    cmd = """set cone_of_influence
read_model -i q.smv
go
dynamic_var_ordering -e sift
echo BEGIN_initial_V16
check_invar -p "!v16_initial"
echo END_initial_V16
echo BEGIN_member_V16
check_invar -s backward -p "!v16_member"
echo END_member_V16
quit
"""
    (d / "commands").write_text(cmd)
    log = d / "result.log"
    with log.open("xb") as out:
        try:
            status = subprocess.run(
                ["NuSMV", "-int"],
                check=False,
                input=cmd.encode(),
                stdout=out,
                stderr=subprocess.STDOUT,
                cwd=d,
                timeout=args.timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            status = "timeout"
    claims = decode(log.read_text(errors="replace"), ["initial", "member"], status)
    row = {
        "key": r["key"],
        "mode": r["mode"],
        "status": status,
        "verdict": claims["member"],
        "model": r["model"],
        "query": digest(q),
        "log": digest(log),
    }
    write(d / "row.json", row)
    print(name, status, claims, flush=True)
    return row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    args.output.mkdir()
    cases = get(args.source / "all.json")
    cases.sort(key=lambda r: r["key"] == "dev-080")
    with ThreadPoolExecutor(args.workers) as pool:
        out = list(pool.map(lambda r: check(args, r), cases))
    write(args.output / "all.json", out)


if __name__ == "__main__":
    main()
