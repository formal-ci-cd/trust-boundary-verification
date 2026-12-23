"""Construct and replay two executions with an identical prefix and fixed actors."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v261"), str(V / "v246")]
from paths246 import complete_log, completion, dump, frames, preserves, read, run
from threshold import design, encode, files, require, sha

PIN = "562c12e6fb7cbab7ab25d8640ffa73b3b0b4d775004cdeb3dd37eeb259044f8b"


def schedules(m, n, k, replace):
    jobs = {v["id"]: i for i, v in enumerate(m["ir"]["jobs"])}
    ns, ks = (
        [jobs[f"{prefix}{i}"] for i in range(size)]
        for prefix, size in [("n", n), ("k", k)]
    )
    j = jobs["report"]
    owner = ks[n - 1] if replace else ns[0]
    [slot] = [i + 1 for i, v in enumerate(m["objects"]) if v["job"] == owner]
    oid = m["objects"][slot - 1]["id"]
    [receipt] = [r for r in m["object_receipts"] if r["object"] == oid]
    actions = []

    def select(job, delete=False, choice=0):
        values = {
            "actor": str(job + 1),
            "operation_success": "TRUE",
            "cancel_job": "0",
            f"choice_j{j}_s0": str(choice),
        }
        values.update(
            {f"artifact_delete_j{i}_s1": str(delete and job == i).upper() for i in ks}
        )
        actions.append(values)

    def start(job):
        select(job)
        select(job)

    for i in range(n - 1):
        start(ns[i + 1])
        select(ns[i + 1])
        start(ks[i])
        select(ks[i], True)
    start(ks[n - 1])
    start(ns[0])
    select(ns[0])
    c = len(actions)
    select(ks[n - 1], replace)
    select(ks[n - 1])
    for job in ks[: n - 1]:
        select(job)
    for job in ks[n:]:
        start(job)
        select(job)
        select(job)
    select(j)
    select(j, choice=slot)
    return actions, c, oid, receipt, ks[n - 1], slot


def xml(actions, c, prefix):
    tree = ET.Element(
        "counter-example", type="0", id="1", desc="Same save; one different decision"
    )

    def group(node, kind, index, values):
        section = ET.SubElement(node, kind, id=str(index))
        for key, val in sorted(values.items()):
            ET.SubElement(section, "value", variable=key).text = val

    for i in range(len(actions) + 1):
        node = ET.SubElement(tree, "node")
        values = prefix[i] if prefix and i <= c else {"fork_r0": "TRUE"}
        group(node, "state", i + 1, values)
        if i < len(actions):
            group(node, "input", i + 2, actions[i])
    ET.SubElement(tree, "loops").text = " "
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True)


def replay(d, m, n, k, replace, prefix, audit):
    actions, c, oid, rc, actor, slot = schedules(m, n, k, replace)
    tag = "replace" if replace else "keep"
    raw = xml(actions, c, prefix)
    args = ["NuSMV", "-int"]
    inp = d / (tag + ".xml")
    meta = d / (tag + ".json")
    if not audit:
        inp.write_bytes(raw)
        dump(meta, run(args, d, tag, completion(tag)))
    call = read(meta.read_bytes())
    require(inp.read_bytes() == raw and call["cmd"] == args and call["code"] == 0, tag)
    log = (d / (tag + ".log")).read_text()
    complete_log(log, len(actions) + 1)
    full = (d / (tag + "-full.xml")).read_bytes()
    xs, us = frames(full, m, True)
    preserves(frames(raw, m, False), (xs, us))
    require(actions == us, "all inputs")
    rule = m["run_pair"]["denied_artifact_route"]
    target = rule["object"]
    require(
        xs[c - 1][target] == "FALSE"
        and xs[c][target] == xs[c][target + "_untrusted"] == "TRUE",
        "save",
    )
    require(
        xs[c + 1][target] == str(not replace).upper()
        and xs[c + 1][f"artifact_pending_j{actor}_s1"] == "TRUE",
        "delete",
    )
    require(
        (oid == target) == (not replace)
        and xs[-2][oid] == "TRUE"
        and xs[-2][oid + "_untrusted"] == "TRUE",
        "generation",
    )
    require(
        xs[-1][rule["history"]] == str(not replace).upper()
        and xs[-1][rc["received"]] == xs[-1][rc["untrusted"]] == "TRUE"
        and xs[-1][f"pc_j{rc['job']}"] == "done",
        "receipt",
    )
    require(all(xs[-1][f"pc_j{i}"] == "done" for i in range(n + k)), "upstream")
    return (
        xs,
        us,
        {
            "target": target,
            "owner": oid,
            "slot": slot,
            "state": sha(encode(xs[c])),
            "prefix": sha(encode([xs[: c + 1], us[:c]])),
            "c": c,
            "actors": [int(u["actor"]) for u in us],
            "variables": len(xs[c]),
            "trace": sha(full),
            "log": sha(log.encode()),
        },
    )


def pair(d, b, ref, audit):
    n, k, split = ref["args"]
    require(split and k >= n, "range")
    y = files(*ref["args"])
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "all.smv",
    ]
    if not audit:
        d.mkdir()
        for name, blob in y.items():
            (d / name).write_bytes(blob)
        dump(d / "compile.json", run(cmd, d, "compile"))
    call = read((d / "compile.json").read_bytes())
    require(
        call["cmd"] == cmd
        and call["code"] == 0
        and all(sha((d / name).read_bytes()) == s for name, s in ref["sha"].items()),
        "compile",
    )
    m = read((d / "all.smv.map.json").read_bytes())
    xs, us, a = replay(d, m, n, k, False, None, audit)
    ys, vs, z = replay(d, m, n, k, True, xs, audit)
    c = a["c"]
    require(
        a["prefix"] == z["prefix"] and xs[: c + 1] == ys[: c + 1] and us[:c] == vs[:c],
        "prefix",
    )
    delta = [
        (i, t)
        for i, (u, v) in enumerate(zip(us, vs, strict=True))
        for t in u
        if u[t] != v[t]
    ]
    require(
        delta
        == [
            (c, f"artifact_delete_j{int(us[c]['actor']) - 1}_s1"),
            (len(us) - 1, f"choice_j{n + k}_s0"),
        ],
        "input delta",
    )
    return {
        "model": sha((d / "all.smv").read_bytes()),
        "keep": a,
        "replace": z,
        "changes": [list(t) for t in delta],
    }


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    data = design()
    require(sha(encode(data)) == PIN, "design")
    ref = {k: r for k, r in data.items() if r["args"][-1] and r["expected"]["c_branch"]}
    require(len(ref) == 25, "count")
    if pilot:
        ref = {k: ref[k] for k in ("01-01-split", "02-02-split", "02-03-split")}
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                ref, pool.map(lambda k: pair(d / k, b, ref[k], audit), ref), strict=True
            )
        )
    report = {
        "pin": PIN,
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "rows": rows,
    }
    if not audit:
        dump(d / "results.json", report)
    require(report == read((d / "results.json").read_bytes()), "results")
    print("paired complete paths", len(rows))


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
