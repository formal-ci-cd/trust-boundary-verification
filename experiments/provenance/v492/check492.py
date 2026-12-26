"""Audit exactly one per-transition input tag; optionally reconstruct the original SAT inputs."""

import gzip
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from pin492 import KEY, KINDS, SOURCES, TOOLS, D, annotate, initial, read, require, sha

COMMAND = b"""read_model -i ../model.smv
go_bmc
read_trace fixed.xml
execute_partial_traces -e sat 1
execute_traces -e sat 2
show_traces -p 0 -o verified.txt 2
show_traces -p 1 -d -o full.txt 2
quit -x
"""
PROBE = b"""
CTLSPEC NAME compiler_initial_state_probe := FALSE;
INVARSPEC NAME compiler_finite_initial_probe := FALSE;
CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;
"""


def reconstruct(root, binary, seed):
    from lift489 import inventory, prepare

    require(sha(binary.read_bytes()) == TOOLS[0], "binary")
    src = root / "trial/rest" / KEY
    cap = root / "captured" / KEY
    src.parent.mkdir(parents=True)
    cap.mkdir(parents=True)
    row, _ = prepare(src, binary, inventory()[KEY])
    ref = read((D.parent / "v489/rest.json").read_bytes())["full"][KEY]
    require(all(row[n] == ref[n] for n in ("model", "mapping")), "compiled")
    original = (src / "pair.smv").read_bytes()
    model = (
        b"".join(
            t
            for t in original.splitlines(keepends=True)
            if not t.strip().startswith(b"CTLSPEC NAME ")
        )
        + b"\n"
        + PROBE
    )
    for name, data in [
        ("model.smv", model),
        ("fixed.xml", seed),
        ("verify.cmd", COMMAND),
    ]:
        require(sha(data) == SOURCES[name], name)
        (cap / name).write_bytes(data)


def check():
    seed = gzip.decompress((D / "fixed.xml.gz").read_bytes())
    _, actors = initial(seed)
    require(sha(COMMAND) == SOURCES["verify.cmd"], "commands")
    rows = read((D / "results.json").read_bytes())
    require(set(rows) == set(KINDS), "groups")
    for k, r in rows.items():
        doc = annotate(seed, actors, k)
        require(sha(doc) == r["xml"] and not r["timeout"], k)
        nodes = ET.fromstring(doc).findall("node")
        require(
            all(len(x.findall("input")) == int(i < 200) for i, x in enumerate(nodes)), k
        )
        forced = 0
        for i, x in enumerate(nodes[:-1]):
            u = x.find("input")
            require(u.get("id") == str(i + 2) and len(u) <= 1, k)
            if len(u):
                forced += 1
                require(
                    u[0].get("variable") == "actor"
                    and u[0].text == ("0" if k == "wrong" and i == 0 else actors[i]),
                    k,
                )
        require(
            forced
            == r["forced"]
            == (200 if k in ("all", "wrong") else 0 if k == "free" else 100),
            k,
        )
        if k == "wrong":
            require(r["status"] == "rejected" and "inputs" not in r, k)
        else:
            require(
                r["status"] == "complete"
                and r["exit"] == 0
                and [x["actor"] for x in r["inputs"]] == actors,
                k,
            )
        print(k, r["status"], forced, r["elapsed_ms"])
    return seed


if __name__ == "__main__":
    seed = check()
    if len(sys.argv) > 1:
        root, b = sys.argv[1:]
        reconstruct(Path(root), Path(b).resolve(), seed)
