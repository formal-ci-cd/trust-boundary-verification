"""Accept only a complete, hash-linked set of NuSMV logs and per-task exit codes."""

import hashlib
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

from cohort import COMMANDS, digest, lines, require
from controls import decode


def read(root, logs, kind):
    d = root / kind
    expected = {
        str(r["id"]): r["solver"][kind + "_sha"]
        for r in lines(root / "rows.jsonl")
        if kind + "_sha" in r.get("solver", {})
    }
    ids = (d / "order").read_text().splitlines()
    require(len(ids) == len(expected) > 0 and set(ids) == set(expected), "order")
    require((d / "commands").read_bytes() == COMMANDS[kind], "requests")
    for k in ids:
        require(digest(d / (k + ".smv")) == expected[k], "model")
    require(
        (d / "SHA256SUMS").read_text()
        == "".join(
            digest(f) + "  " + f.name + "\n"
            for f in [d / "commands", d / "order", *[d / (k + ".smv") for k in ids]]
        ),
        "manifest",
    )
    output = {}
    with tarfile.open(logs / (kind + ".tgz"), "r:gz") as t:
        files = [m.name.removeprefix("./") for m in t if m.isfile()]
        require(
            sorted(files) == sorted(k + "/" + f for k in ids for f in ["status", "solver.log"]),
            "incomplete archive",
        )
        for k in ids:
            log = t.extractfile("./" + k + "/solver.log").read()
            code, elapsed, sha, name = t.extractfile("./" + k + "/status").read().decode().split()
            require(name == "solver.log" and hashlib.sha256(log).hexdigest() == sha, "log")
            row = decode(kind, log, int(code))
            if int(code) != 0:
                row["existence"] = "unknown"
            output[k] = dict(row, seconds=int(elapsed), exit=int(code), model=expected[k], sha=sha)
    return output


def main(root, logs):
    report = {}
    for kind in COMMANDS:
        v = read(root, logs, kind)
        print(
            kind,
            len(v),
            *(
                dict(Counter(r[col] for r in v.values()))
                for col in ["exit", "invariant", "existence"]
            ),
            max(r["seconds"] for r in v.values()),
        )
        report[kind] = {
            "rows": v,
            "logs": digest(logs / (kind + ".tgz")),
            "pin": digest(root / kind / "SHA256SUMS"),
        }
    (logs / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
