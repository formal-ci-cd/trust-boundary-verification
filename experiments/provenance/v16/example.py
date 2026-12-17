"""Extract the two shortest illustrations from a single BDD log, without workflow execution."""

import re
import sys
from pathlib import Path

from paired import get
from results import solver
from scan import digest, require, write


def trace(text, name):
    log = text.split("BEGIN_" + name + "_V16")[1].split("END_" + name + "_V16")[0]
    parts = re.split(r"-> State: \d+\.(\d+) <-", log)
    path = []
    state = {}
    for i in range(1, len(parts), 2):
        require(int(parts[i]) == len(path) + 1, "state gap")
        values = parts[i + 1].split("-> Input:")[0]
        state.update(re.findall(r"^ +(\w+) = (\w+) *$", values, re.MULTILINE))
        path.append(
            {
                "a": state["pc_j0"],
                "b": state["pc_j1"],
                "saved": state["object_0"] == "TRUE",
                "received": state["member_receipt_0"] == "TRUE",
                "before": state["v16_prior"] == "TRUE",
                "download": bytes.fromhex(state["outcome_j1_s0"][1:]).decode(),
            }
        )
    require(path[-1]["saved"], "not saved")
    if name == "early":
        require(
            path[-1]["before"]
            and not path[-1]["received"]
            and path[-1]["download"] == "failure",
            "not early",
        )
    else:
        require(
            path[-1]["received"] and path[-1]["download"] == "success", "not received"
        )
    return path


def main(root, dest):
    d = root / "mini/write-0000/bdd"
    values = solver(d)
    require(values["early"] == values["received"] == "reach", "two paths")
    other = solver(root / "mini/write-0100/bdd")
    require(other["early"] == "unreachable" and other["received"] == "reach", "needs")
    src = root / "reference/write-0000/input.yml"
    ordered = root / "reference/write-0100/input.yml"
    require(
        src.read_text() == ordered.read_text().replace("    needs: a\n", ""), "one edit"
    )
    expected = get(root / "reference/expected.json")
    require(digest(src) == expected["write-0000"]["yaml"], "source")
    log = (d / "result.log").read_text()
    write(
        dest,
        {
            "yaml": digest(src),
            "query_model": digest(d / "q.smv"),
            "log": digest(d / "result.log"),
            "early": trace(log, "early"),
            "received": trace(log, "received"),
            "needs": {"early": other["early"], "received": other["received"]},
        },
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
