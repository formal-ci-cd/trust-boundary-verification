"""Reproduce shared and disjoint initial conditions, preserving the entire sender trajectory."""

import gzip
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v501", "v468", "v505")]
from inputs468 import at, inputs
from measure505 import TOOLS
from paths501 import (
    complete_log,
    completion,
    encode,
    frames,
    load,
    preserves,
    receipt,
    replay,
    require,
    run_process,
    sha,
    trial,
    xml,
)

PAIRS = (12742, 12750)
KEYS = ("atomic0", "atomic1", "split0", "split1", "splitLate")


def operations(tag):
    late = tag == "splitLate"
    seq = (
        [3] * 3 + [1] * 4 + [2] * 3 + [4] * 3 + [2] + [5, 5, 6]
        if late
        else [4] * 3 + [3] * 3 + [1, 2, 5, 6, 6]
    )
    return [
        {
            "actor": str(a),
            "cancel_job": "0",
            "operation_success": "TRUE",
            "artifact_delete_j0_s1": "TRUE",
            "artifact_delete_j1_s1": "TRUE",
            "choice_j4_s0": ("4" if late else "0"),
            "choice_j5_s0": ("0" if late else "4"),
        }
        for a in seq
    ]


def origin():
    return load(V / "v508/pilot.json.gz")["rows"]


def record(item, tag, anchor):
    d, raw, m = item
    us = operations(tag)
    init = {"fork_r0": "TRUE", "send_write_tokens": str(tag.endswith("1")).upper()}
    if anchor:
        init = {**anchor, **init}
        if tag.startswith("split"):
            init.update(artifact_pending_j0_s1="FALSE", artifact_pending_j1_s1="FALSE")
    xs = [init] + [{} for _ in us]
    seed = d / (tag + ".xml")
    xml(seed, xs, us)
    commands = d / (tag + ".cmd")
    commands.write_bytes(
        completion(tag).replace(
            b"quit -x", f"show_traces -p 4 -o {tag}-defs.xml 2\nquit -x".encode()
        )
    )
    log = d / (tag + ".log")
    obs = run_process(["NuSMV", "-int"], d, log, commands, limit=120)
    require(not obs["exit"] and not obs["timeout"], (tag, log.read_text()[-230:]))
    complete_log(log.read_text(), len(xs))
    blob = (d / (tag + "-full.xml")).read_bytes()
    ys, vs = frames(blob, m, True)
    preserves((xs, us), (ys, vs))
    require(us == vs, tag)
    doc = ET.parse(d / (tag + "-defs.xml")).findall("node")
    last = {e.attrib["variable"]: e.text for e in doc[-1].find("state")}
    require(
        len(doc) == len(ys) and all(last.get(n, v) == v for n, v in ys[-1].items()), tag
    )
    target = receipt(m, [{"values": s} for s in ys], tag != "splitLate", "report")
    with TemporaryDirectory(dir=d) as tmp:
        folder = Path(tmp)
        (folder / "pair.smv").write_bytes(raw)
        proof = replay(folder, ys, us, False)[:2]
    return {
        "source": sha(raw),
        "states": ys,
        "inputs": us,
        "fixed": proof,
        "log": obs["log"],
        "route": target,
        "tag": last["delivery_object_3_gain"],
        "plain": last["delivery_object_3_plain"],
        "xml": sha(blob),
    }


def compare(data):
    require(data.keys() == set(KEYS), "inputs")
    refs = origin()
    base = data["atomic0"]["states"][0]
    for tag, r in data.items():
        split = tag.startswith("split")
        late = tag == "splitLate"
        issued = tag.endswith("1")
        xs, us = r["states"], r["inputs"]
        expect = {**base, "send_write_tokens": str(issued).upper()}
        if split:
            expect.update(
                artifact_pending_j0_s1="FALSE", artifact_pending_j1_s1="FALSE"
            )
        require(
            xs[0] == expect and len(xs) == len(us) + 1 and us == operations(tag), tag
        )
        require(r["source"] == refs[str(PAIRS[int(split)]) + "-u"][3], tag)
        require(
            r["route"]
            == [
                "object_3",
                3,
                1,
                4 if late else 5,
                "read" if late else "write",
                13 if late else 3,
                16 if late else 11,
            ],
            tag,
        )
        require(
            r["tag"] == str(not issued and not late).upper()
            and r["plain"] == str(issued or late).upper(),
            tag,
        )
        require(
            xs[-1]["pc_j2"] == ("done" if late else "failed")
            and xs[-1]["pc_j1"] == ("done" if late else "skipped"),
            tag,
        )
        require(all(x["object_3"] == "TRUE" for x in xs[r["route"][5] :]), tag)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "seed.xml"
            xml(path, xs, us)
            require(sha(path.read_bytes()) == r["fixed"][0], tag)
        print(tag, r["tag"], r["route"], len(us))
    early = data["split0"]["states"]
    late = data["splitLate"]["states"]
    require(
        early[0] == late[0]
        and early[3]["object_3"] == late[13]["object_3"] == "TRUE"
        and early[3]["pc_j2"] == "waiting"
        and late[13]["pc_j2"] == "done"
        and late[13]["artifact_pending_j1_s1"] == "TRUE",
        "different save states",
    )
    for prefix in ("atomic", "split"):
        a, b = [data[prefix + n] for n in "01"]
        require(
            a["inputs"] == b["inputs"]
            and all(
                {**x, "send_write_tokens": "TRUE"} == y
                for x, y in zip(a["states"], b["states"], strict=True)
            ),
            "only token",
        )


def main(work, b):
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    refs = origin()
    rows = {}
    for i in PAIRS:
        k = str(i) + "-u"
        ref = refs[k]
        item = trial(work, b, k, inputs(*at(i)), {"model": ref[3], "mapping": ref[4]})
        for tag in KEYS[:2] if i == PAIRS[0] else KEYS[2:]:
            rows[tag] = record(item, tag, rows["atomic0"]["states"][0] if rows else {})
    compare(rows)
    with (work / "paths.json.gz").open("xb") as f:
        f.write(gzip.compress(encode(rows), mtime=0))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        compare(load(D / "paths.json.gz"))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
