"""Post-hoc test on a blocked matrix join. Check the lemmas, never assume them."""

import sys
from pathlib import Path
from types import SimpleNamespace

from checker16 import solve
from paired import get
from scan import digest, require, write


def main(root, dest):
    dest.mkdir()
    key = "dev-352"
    src = root / "strict" / key
    m = get(src / "model.smv.map.json")
    code = (src / "model.smv").read_text()
    disabled = [
        o
        for o in m["objects"]
        if not o["cache"]
        and not o["include_hidden_files"]
        and all("/.bin/" in x for x in o["patterns"])
    ]
    blocked = {o["job"] for o in disabled}
    require(len(blocked) == 8, "matrix group")
    for o in disabled:
        guard = f"upload_j{o['job']}_s{o['step']}_available :="
        [line] = [x for x in code.splitlines() if x.strip().startswith(guard)]
        require("TRUE & FALSE" in line, "empty witness")
    receivers = {r["job"] for r in m["object_receipts"]}
    require(receivers == {0, 13, 15}, "receiver set")
    receipt = [r["received"] for r in m["object_receipts"]]
    suppressed = [
        f"!(pc_j{i} in {{waiting, skipped, cancelled}})" for i in sorted(receivers)
    ]
    clauses = [f"pc_j{i} = done" for i in sorted(blocked)]
    queries = {
        "initial": "TRUE",
        "barrier": "(" + " | ".join(receipt + suppressed + clauses) + ")",
    }
    args = SimpleNamespace(method="sat", bound=4, timeout=90)
    result = solve(args, key, src, dest, queries)
    print(result["answers"])
    write(
        dest / "all.json",
        [
            {
                "key": key,
                "mode": "strict",
                "model": digest(src / "model.smv"),
                "verdict": "unreachable"
                if result["answers"]["barrier"] == "unreachable"
                else "unknown",
            }
        ],
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
