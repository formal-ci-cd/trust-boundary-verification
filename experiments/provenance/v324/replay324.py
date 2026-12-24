"""Fix one full prefix in two SAT-completed and re-executed traces. No workflow runs."""

import shutil
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v322"), str(V / "v264")]
from both322 import PIN, data, encode, need, probe, registry, sha, vector
from check301 import parse
from traces264 import complete_log, completion, dump, frames, preserves, read, run, xml

from check324 import check

CASE = "left-010000110"
NAMES = ("hazel", "willow", "onpass", "onfail")
TOOLS = [
    "b7cce09378aec41cc35e7ef5ab55a7aeb226d4bb083abd4ee22589af673eda93",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
OBS = ["boundary_outcome_" + x for x in ("saved", "sent", "end", "yes", "no")] + [
    "pr_object_restored",
    "pr_artifact_boundary",
]
SPLIT = 5


def run_once(d, audit, cmd, key, stdin=None):
    p = d / (key + ".json")
    if not audit:
        dump(p, run(cmd, d, key, stdin))
    rec = read(p.read_bytes())
    need(rec["code"] == 0 and rec["cmd"] == cmd, key)


def model(d, b, audit):
    need(sha(encode(registry())) == PIN, "registry")
    [(_, files, row)] = [case for case in data() if case[0] == CASE]
    for name, raw in files.items():
        p = d / name
        if not audit:
            p.write_bytes(raw)
        need(p.read_bytes() == raw and sha(raw) == row["hashes"][name], name)
    run_once(
        d,
        audit,
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "compile",
    )
    smv = (d / "pair.smv").read_bytes()
    m = read((d / "pair.smv.map.json").read_bytes())
    need(
        [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostics",
    )
    bound, props = probe("optional", {"willow"}, m, smv)
    need(
        sha(bound)
        == "5f17dd02d605e0a2e008a71b7e9895e1552658ea2f048cc15404ca3c4cd638eb",
        "v322 probe",
    )
    need(
        [j["id"] for j in m["ir"]["jobs"]] == ["hazel", "willow", "onfail", "onpass"],
        "job order",
    )
    need(
        [j["permissions"]["contents"] for j in m["ir"]["jobs"]]
        == ["read", "read", "read", "write"],
        "rights",
    )
    need(
        [(o["id"], o["job"]) for o in m["objects"]]
        == [("object_0", 0), ("object_1", 1)],
        "owners",
    )
    need(
        [(r["received"], r["object"], r["job"]) for r in m["object_receipts"]]
        == [(f"object_receipt_{i}", f"object_{i % 2}", 2 + i // 2) for i in range(4)],
        "receivers",
    )
    for rec in m["object_receipts"]:
        key = rec["received"]
        need(
            m["run_pair"]["object_restorations"][key] == key + "_pr_restored"
            and rec["untrusted"] == key + "_untrusted",
            key,
        )
    p = d / "probe.smv"
    if not audit:
        p.write_bytes(bound)
    need(p.read_bytes() == bound, "probe")
    run_once(d, audit, ["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"], "ctl")
    log = (d / "ctl.log").read_bytes()
    answers, _ = parse(log.decode(), {"properties": props})
    bits = "".join(str(int(answers[t])) for t in props)
    need(bits == vector(row["optional"]) and len(bits) == 42, "CTL")
    print("42 CTL", bits, sha(log))
    return m, smv


def replay(d, m, key, replace, prefix, audit):
    jobs = {j["id"]: i for i, j in enumerate(m["ir"]["jobs"])}
    a, b, p, f = [jobs[n] for n in NAMES]
    slots = {obj["job"]: i for i, obj in enumerate(m["objects"], 1)}
    # Both selectors are fixed in both executions; only one receiving job will be active.
    actors = [a, a, a, b, b, b, p, f, p if replace else f]
    inputs = [
        {
            "actor": str(j + 1),
            "cancel_job": "0",
            "operation_success": "TRUE",
            f"artifact_delete_j{b}_s1": str(t == SPLIT and replace).upper(),
            f"choice_j{p}_s0": str(slots[b]) if t == 8 else "0",
            f"choice_j{f}_s0": str(slots[a]) if t == 8 else "0",
        }
        for t, j in enumerate(actors)
    ]
    seed = xml(inputs, SPLIT, prefix)
    request = (
        completion(key)
        .replace(b"all.smv", b"pair.smv")
        .replace(
            b"quit -x", f"show_traces -p 4 -o {key}-defines.xml 2\nquit -x".encode()
        )
    )
    path = d / (key + ".xml")
    if not audit:
        path.write_bytes(seed)
    need(path.read_bytes() == seed, "seed")
    run_once(d, audit, ["NuSMV", "-int"], key, request)
    log = (d / (key + ".log")).read_bytes()
    complete_log(log.decode(), len(actors) + 1)
    raw = (d / (key + "-full.xml")).read_bytes()
    xs, us = frames(raw, m, True)
    preserves(frames(seed, m, False), (xs, us))
    need(us == inputs, "assignment")
    full = ET.fromstring((d / (key + "-defines.xml")).read_bytes())
    define = []
    for state, node in zip(xs, full.findall("node"), strict=True):
        rendered = {el.attrib["variable"]: el.text for el in node.find("state")}
        need(all(rendered.get(k, v) == v for k, v in state.items()), "same trace")
        ds = {
            el.attrib["variable"]: el.text
            for el in node.find("state")
            if el.attrib["variable"] in OBS
        }
        need(set(ds) == set(OBS), ds)
        define.append(ds)
    need(len(define) == len(xs), "trace")
    return {
        "states": xs,
        "inputs": us,
        "definitions": define,
        "log": sha(log),
        "trace": sha(raw),
    }


def main(d, b, audit):
    def tools():
        return [sha(x.read_bytes()) for x in [b, Path(shutil.which("NuSMV"))]]

    need(tools() == TOOLS, "version")
    if not audit:
        d.mkdir()
    m, smv = model(d, b, audit)
    print(
        Counter(v["kind"] for v in m["variables"].values()),
        [(k, v["domain"]) for k, v in m["variables"].items() if v["kind"] == "IVAR"],
    )
    first = replay(d, m, "keep", False, None, audit)
    second = replay(d, m, "replace", True, first["states"], audit)
    need(tools() == TOOLS, "version")
    result = {
        "case": CASE,
        "tools": TOOLS,
        "model": sha(smv),
        "keep": first,
        "replace": second,
    }
    check(result)
    p = d / "results.json"
    if not audit:
        dump(p, result)
    need(read(p.read_bytes()) == result, "repeat")
    print("ok")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--audit" in sys.argv
    )
