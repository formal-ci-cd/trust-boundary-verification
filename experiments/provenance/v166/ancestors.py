"""Vary one dependency edge across two receiver jobs, keeping the source unchanged."""

import sys
from itertools import product
from pathlib import Path

from scenarios import NAMES, document, dump, need, sha


def freeze(d):
    idx = {}
    ends = ["success", "failure"]
    cases = product(
        ends,
        [*ends, "skipped"],
        ["default", "force_ok", "force_fail"],
        [True, False],
        ends,
        ["read", "write"],
    )
    for i, spec in enumerate(cases):
        done, gate, bridge, linked, expected, permission = spec
        src, reader, settings = document(done, gate, "failure", expected, permission)
        edge = "    needs: gate\n" if linked else ""
        guard = "" if bridge == "default" else "    if: always()\n"
        body = "exit 1" if bridge == "force_fail" else "echo complete"
        more = f"""  bridge:
{edge}{guard}    runs-on: ubuntu-latest
    steps:
      - run: {body}
  receive:
    needs: bridge
"""
        token = b"  receive:\n    needs: gate\n"
        need(reader.count(token) == 1, "substitution")
        files = [src, reader.replace(token, more.encode()), settings]
        # The status set is defined per job. There is no propagation across the event boundary.
        failed = set()
        if gate == "failure":
            failed.add("gate")
        if bridge == "force_fail":
            failed.add("bridge")
        parents = {"bridge", "gate"} if linked else {"bridge"}
        hit = bool(failed & parents) and done == expected
        label = {
            "start": True,
            "save": True,
            "p2": hit,
            "write": hit and permission == "write",
            "path_receive_send": hit,
        }
        k = f"h{i:03d}"
        unit = d / "inputs" / k
        unit.mkdir(parents=True)
        for name, data in zip(NAMES, files, strict=True):
            (unit / name).write_bytes(data)
        idx[k] = dict(
            zip(["source", "reader", "scenario"], map(sha, files), strict=True),
            question="external_pr",
            no_cancel=True,
            parameters=spec,
            expected=label,
        )
    need(
        len({(r["source"], r["reader"]) for r in idx.values()}) == len(idx) == 144,
        "duplicate",
    )
    dump(d / "index.json", idx)
    print(
        sha((d / "index.json").read_bytes()),
        sum(r["expected"]["p2"] for r in idx.values()),
    )


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
