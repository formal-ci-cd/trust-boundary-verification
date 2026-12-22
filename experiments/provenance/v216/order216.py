"""Preserve every variable and transition. Reorder the BDD encoding by job."""

import re
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v212"), str(V / "v213")]
from measure212 import probes, read, require, sha


def rearrange(bits, m):
    require(len(bits) == len(set(bits)) > 0, "unique bits")
    owners = {obj["id"]: obj["job"] for obj in m["objects"]}
    owners.update({r["received"]: r["job"] for r in m["object_receipts"]})

    def group(token):
        name = token.split(".", 1)[0]
        kind = m["variables"][name]["kind"]
        if kind == "IVAR":
            return (-3, 0)
        if kind == "FROZENVAR":
            return (-2, 0)
        j = re.search(r"_j([0-9]+)(?:_|$)", name)
        if j:
            rank = next(
                (
                    i
                    for i, s in enumerate(
                        [
                            "pc_",
                            "had_failure_",
                            "cancelled_",
                            "outcome_",
                            "conclusion_",
                            "file_",
                        ]
                    )
                    if name.startswith(s)
                ),
                6,
            )
            return int(j[1]), rank
        obj = re.match(r"object_(?:receipt_)?[0-9]+(?=_|$)", name)
        if obj:
            return owners[obj[0]], 7
        return len(m["ir"]["jobs"]), 8

    ans = sorted(bits, key=group)
    require(ans != bits and set(ans) == set(bits), "permutation")
    return ans


def selected(base, entries):
    m = read(base / "pair.smv.map.json")
    smv = (base / "pair.smv").read_bytes()
    require(sha(smv) == entries["sha"], "SMV")
    text, labels = probes(m, len(m["ir"]["jobs"]) - 1, smv.decode())["queries"]
    require(
        (base / "queries.smv").read_bytes() == text.encode()
        and sha(text.encode()) == entries["probes"]["queries"]
        and entries["support"]["status"] == "ok",
        "queries",
    )
    return m, labels
