"""Scale the masked dependency contrast without changing the receiver policy."""

import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v235"))
from scaling235 import WAIT, build, encode, require, sha

PROPS = {
    "receipt": "no_denied_artifact_restored",
    "branch": "no_denied_outcome_saved_branch",
    "aggregate": "no_pr_outcome_saved_branch",
}


def inputs(n, late, chain):
    f = build(n, late, chain)
    reader = f["reader.yml"].decode()
    report = "  report:\n    runs-on: ubuntu-latest\n    permissions: {actions: read, contents: read}\n"
    f["reader.yml"] = (reader + report + reader[reader.index("    steps:") :]).encode()
    cfg = json.loads(f["settings.json"])
    cfg["denied_artifact_route"] = {
        "name": "bundle",
        "from_job": "author0",
        "from_step": 1,
        "to_job": "receive",
        "to_step": 0,
    }
    f["settings.json"] = encode(cfg)
    return f


def design():
    table = {}
    for n in (3, 8, 14, 20, 24, 28, 30):
        for mode in ["wide"] if n == 3 else ["wide", "chain"]:
            for late in (False, True):
                args = (n, late, mode == "chain")
                files = inputs(*args)
                require(
                    files["source.yml"].replace(WAIT.encode(), b"")
                    == inputs(n, False, args[-1])["source.yml"],
                    "one line",
                )
                key = f"{n:02}-{mode}-" + ("late" if late else "early")
                table[key] = {
                    "args": args,
                    "sha": {k: sha(blob) for k, blob in files.items()},
                    "expected": {
                        "receipt": True,
                        "branch": not late,
                        "aggregate": False,
                    },
                }
    require(
        len(table) == 26 and len({r["sha"]["reader.yml"] for r in table.values()}) == 1,
        "panel",
    )
    return table


if __name__ == "__main__":
    print(sha(encode(design())))
