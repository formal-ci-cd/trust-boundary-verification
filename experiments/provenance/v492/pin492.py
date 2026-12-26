"""Intervene on scheduler inputs of one fixed witness without moving a single state."""

import gzip
import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / "v489"), str(D.parent / "v196")]
from lift489 import TOOLS, encode, read, require, run_process, sha

SOURCES = {
    "fixed.xml": "be87570620c54314b3e05897708fc60200061a3c2226e55528b9770d8126f7e9",
    "model.smv": "e00d7c480bce9fa2caceef4fb4dbdf9f5541321fcd6f16d0e96f63ba0bd6fb52",
    "verify.cmd": "ac5090dbd213d271477eb5be86b5c49f8bb52eaed5e2bc43fb8d98c60f70f505",
}
KINDS = ("all", "wrong", "free", "first", "last", "even", "odd")
KEY = "64-chain-R-write"


def initial(seed):
    require(sha(seed) == SOURCES["fixed.xml"], "source")
    nodes = ET.fromstring(seed).findall("node")
    xs = [{x.get("variable"): x.text for x in node.find("state")} for node in nodes]
    require(
        len(xs) == 201 and all(len(x) == 1176 and x.keys() == xs[0].keys() for x in xs),
        "state inventory",
    )
    pcs = {n for n in xs[0] if re.fullmatch(r"pc_j[0-9]+", n)}
    require(len(pcs) == 65, "jobs")
    actors = []
    for a, b in pairwise(xs):
        [pc] = [n for n in pcs if a[n] != b[n]]
        actors.append(str(1 + int(pc[4:])))
    return xs, actors


def annotate(seed, actors, kind):
    parts = seed.split(b"</state>")
    require(kind in KINDS and len(parts) == len(actors) + 2, kind)
    require(seed.count(b"<input ") == len(actors), "input count")
    for i, actor in enumerate(actors):
        prefix = f'<input id="{i + 2}">'.encode()
        require(parts[i + 1].startswith(prefix + b"</input></node>"), (kind, i))
        if (
            kind in ("all", "wrong")
            or (kind == "even" and not i % 2)
            or (kind == "odd" and i % 2)
            or (kind == "first" and i < 100)
            or (kind == "last" and i >= 100)
        ):
            value = "0" if kind == "wrong" and i == 0 else actor
            parts[i + 1] = (
                prefix
                + f'<value variable="actor">{value}</value>'.encode()
                + parts[i + 1][len(prefix) :]
            )
    xml = b"</state>".join(parts)
    require(
        xml.count(b"<input ") == 200
        and re.sub(rb'<value variable="actor">[0-9]+</value>', b"", xml) == seed,
        kind,
    )
    return xml


def measure(root, data, seed, xs, actors, kind):
    d = root / kind
    d.mkdir()
    xml = annotate(seed, actors, kind)
    (d / "fixed.xml").write_bytes(xml)
    (d / "verify.cmd").write_bytes(data["verify.cmd"])
    log = d / "sat.log"
    obs = run_process(["NuSMV", "-source", "verify.cmd"], d, log, limit=900)
    obs.update(xml=sha(xml), forced=xml.count(b'<value variable="actor">'))
    text = log.read_text()
    require("Trace is stored at 1 index" in text, kind)
    if obs["timeout"]:
        obs["status"] = "unknown"
    elif kind == "wrong":
        require(
            "Trace could not be completed." in text
            and "Trace 2 execution completed successfully." not in text,
            kind,
        )
        obs["status"] = "rejected"
    else:
        require(
            not obs["exit"]
            and "Trace 2 execution completed successfully." in text
            and "Trace was successfully completed." in text
            and "200 steps performed." in text
            and not re.search(
                r"\b(error|fatal|aborting|undefined)\b", text, re.IGNORECASE
            ),
            (kind, text[-400:]),
        )
        full = (d / "full.txt").read_bytes()
        verified = (d / "verified.txt").read_bytes()
        obs.update(status="complete", full=sha(full), verified=sha(verified))
        require(b"pr_artifact_boundary = TRUE" in verified, kind)
        # NuSMV -p 1 prints every nonsingleton value. Compare all scalar state variables.
        pieces = re.split(r"(?m)^\s*-> State: [0-9]+\.[0-9]+ <-\s*$", full.decode())[1:]
        require(len(pieces) == len(xs), (kind, len(pieces)))
        meta = data["map"]["variables"]
        results = []
        for i, (piece, x) in enumerate(zip(pieces, xs, strict=True)):
            assignments = dict(re.findall(r"(?m)^\s*(\w+) = (\S+)\s*$", piece))
            for n, v in x.items():
                require(
                    assignments.get(n) == v
                    or (n not in assignments and meta[n]["domain"] == "{" + v + "}"),
                    (kind, i, n, v, assignments.get(n)),
                )
            if i < len(actors):
                require(
                    assignments.get("actor") == actors[i],
                    (kind, i, "actor", assignments.get("actor")),
                )
                results.append(
                    {n: assignments[n] for n, v in meta.items() if v["kind"] == "IVAR"}
                )
        obs["inputs"] = results
    return obs


def execute(root, source):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == TOOLS[1], "solver")
    cap = source / "captured" / KEY
    data = {n: (cap / n).read_bytes() for n in SOURCES}
    require(all(sha(data[n]) == v for n, v in SOURCES.items()), "files")
    data["map"] = read((source / "trial/rest" / KEY / "pair.smv.map.json").read_bytes())
    seed = data["fixed.xml"]
    xs, actors = initial(seed)
    (root / "model.smv").write_bytes(data["model.smv"])
    (root / "fixed.xml.gz").write_bytes(gzip.compress(seed, mtime=0))
    rows = {}

    def collect(futures):
        for future in as_completed(futures):
            key = futures[future]
            r = rows[key] = future.result()
            (root / key / "result.json").write_bytes(encode(r))
            print(key, r["status"], r["elapsed_ms"], flush=True)

    with ThreadPoolExecutor(5) as pool:
        for kinds in (KINDS[:2], KINDS[2:]):
            collect(
                {
                    pool.submit(measure, root, data, seed, xs, actors, kind): kind
                    for kind in kinds
                }
            )
    (root / "results.json").write_bytes(encode(rows))


if __name__ == "__main__":
    execute(*map(Path, sys.argv[1:]))
