"""Replay two genuine continuations of one post-deletion state using non-executable notes."""

import gzip
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v499", "v264", "v410", "v427")]
from replay427 import read, replay, require, run_process, xml
from select410 import receipt
from side499 import PILOT, build, encode, ident, sha
from traces264 import complete_log, completion, frames, preserves
from trial499 import TOOLS, load

LABELS = ("atomic", "first", "second")


def actions(tag):
    actors = [4] * 3 + [1] * 3 + [2] * 3
    if tag == "first":
        actors.append(2)
    actors += [3] * 3
    if tag == "second":
        actors.append(2)
    receiver = 5 if tag == "second" else 6
    actors += [5, 5, 6] if receiver == 5 else [5, 6, 6]
    return [
        {
            "actor": str(a),
            "operation_success": "TRUE",
            "artifact_delete_j1_s1": "TRUE",
            "cancel_job": "0",
            "choice_j4_s0": "4" if receiver == 5 else "0",
            "choice_j5_s0": "4" if receiver == 6 else "0",
        }
        for a in actors
    ]


def trial(folder, b, k, y, ref):
    d = folder / k
    d.mkdir()
    for name, v in y.items():
        (d / name).write_bytes(v)
    rec = run_process(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
        d,
        d / "compile.log",
    )
    require(not rec["exit"], k)
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    require(sha(raw) == ref["model"] and sha(meta) == ref["mapping"], k)
    (d / "all.smv").write_bytes(raw)
    return d, raw, read(meta)


def solve(item, tag, initial, prefix):
    d, raw, m = item
    us = actions(tag)
    xs = [{"fork_r0": "TRUE", "send_write_tokens": "FALSE"} for _ in range(len(us) + 1)]
    if initial:
        xs[0] = {**initial, "artifact_pending_j1_s1": "FALSE"}
    if prefix:
        xs[: len(prefix)] = prefix
    seed = d / (tag + ".xml")
    xml(seed, xs, us)
    cmd = d / (tag + ".cmd")
    cmd.write_bytes(
        completion(tag).replace(
            b"quit -x", f"show_traces -p 4 -o {tag}-values.xml 2\nquit -x".encode()
        )
    )
    log = d / (tag + ".log")
    obs = run_process(["NuSMV", "-int"], d, log, cmd, limit=90)
    require(not obs["timeout"] and not obs["exit"], (tag, log.read_text()[-285:]))
    complete_log(log.read_text(), len(xs))
    blob = (d / (tag + "-full.xml")).read_bytes()
    ys, vs = frames(blob, m, True)
    preserves((xs, us), (ys, vs))
    require(us == vs, tag)
    nodes = ET.parse(d / (tag + "-values.xml")).findall("node")
    final = {v.attrib["variable"]: v.text for v in nodes[-1].find("state")}
    require(
        len(nodes) == len(xs) and all(final.get(n, v) == v for n, v in ys[-1].items()),
        tag,
    )
    route = receipt(m, [{"values": v} for v in ys], tag != "second", "report")
    with TemporaryDirectory(dir=d) as tmp:
        w = Path(tmp)
        (w / "pair.smv").write_bytes(raw)
        fixed = replay(w, ys, vs, False)[:2]
    return {
        "states": ys,
        "inputs": vs,
        "fixed": fixed,
        "route": route,
        "model": sha(raw),
        "target": final["pr_artifact_boundary"],
        "seed": sha(seed.read_bytes()),
        "completed": sha(blob),
        "log": obs["log"],
    }


def check(rows):
    refs = load(V / "v499/pilot.json.gz")["rows"]
    require(rows.keys() == set(LABELS), "scope")
    success = "v" + b"success".hex()
    fail = "v" + b"failure".hex()
    for tag in LABELS:
        r = rows[tag]
        xs, us = r["states"], r["inputs"]
        x = xs[-1]
        alt = tag == "second"
        key = ident(PILOT, "u", str(int(tag != "atomic")))
        require(
            r["model"] == refs[key]["model"]
            and len(xs) == len(us) + 1
            and us == actions(tag),
            tag,
        )
        require(
            all(
                v["fork_r0"] == "TRUE" and v["send_write_tokens"] == "FALSE" for v in xs
            ),
            tag,
        )
        require(
            all(v["object_3"] == "FALSE" for v in xs[:3])
            and all(v["object_3"] == v["object_3_untrusted"] == "TRUE" for v in xs[3:]),
            tag,
        )
        require(
            xs[6]["object_0"] == "TRUE"
            and xs[9]["object_0"] == "FALSE"
            and x["object_0"] == "FALSE",
            tag,
        )
        require(
            x["object_1"] == str(not alt).upper() and x["object_2"] == str(alt).upper(),
            tag,
        )
        require(
            x["outcome_j1_s1"] == (fail if alt else success)
            and x["conclusion_j1_s1"] == success
            and x["pc_j1"] == "done",
            tag,
        )
        require(
            x["outcome_j2_s1"] == (success if alt else fail)
            and x["pc_j2"] == ("done" if alt else "failed"),
            tag,
        )
        require(
            [x["pc_j4"], x["pc_j5"]]
            == (["done", "skipped"] if alt else ["skipped", "done"]),
            tag,
        )
        require(
            r["route"]
            == [
                "object_3",
                3,
                1,
                4 if alt else 5,
                "read" if alt else "write",
                3,
                len(us) - int(alt),
            ]
            and r["target"] == str(not alt).upper(),
            tag,
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixed.xml"
            xml(path, xs, us)
            require(sha(path.read_bytes()) == r["fixed"][0], tag)
        print(tag, len(us), r["route"], r["target"])
    serial, a, b = [rows[n]["states"] for n in LABELS]
    require(
        a[:10] == b[:10]
        and a[9]["artifact_pending_j1_s1"] == "TRUE"
        and a[10] != b[10],
        "same deletion",
    )
    require(
        all(
            {**s, "artifact_pending_j1_s1": "FALSE"} == t
            for s, t in zip(serial[:9], a[:9], strict=True)
        ),
        "same source",
    )


def execute(root, b):
    require(
        [sha(q.read_bytes()) for q in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    refs = load(V / "v499/pilot.json.gz")["rows"]
    rows = {}
    for split in "01":
        key = ident(PILOT, "u", split)
        item = trial(root, b, key, build(PILOT, "u", split), refs[key])
        if split == "0":
            rows["atomic"] = solve(item, "atomic", None, None)
        else:
            rows["first"] = solve(item, "first", rows["atomic"]["states"][0], None)
            rows["second"] = solve(item, "second", None, rows["first"]["states"][:10])
    check(rows)
    with (root / "paths.json.gz").open("xb") as out:
        out.write(gzip.compress(encode(rows), mtime=0))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(load(D / "paths.json.gz"))
    else:
        execute(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
