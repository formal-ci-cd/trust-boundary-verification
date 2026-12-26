"""Expand a compact receipt witness, keeping the original assignments for every retained job."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v480", "v264")]
from xml.etree import ElementTree as ET

import primary480 as src
from design457 import encode
from primary480 import (
    TOOLS,
    normalize,
    read,
    receipt,
    replay,
    require,
    run_process,
    sha,
)
from replay427 import xml
from traces264 import complete_log, completion, frames, preserves

P = src.parent
NAMES = [
    "no_pr_object_restored",
    "no_pr_object_restored_contents_write",
    "no_pr_artifact_boundary",
]


def inventory():
    a = P.base.registration()
    expected = read((V / "v408/expected.json").read_bytes())
    require(read(encode(a)) == expected, "original inputs")
    P.registration()
    cases = {k: y for k, _, y, _ in P.base.selected()}
    for g in ("pilot", "rest"):
        cases.update(P.keys(g))
    require(len(cases) == 52, "scope")
    return cases


def compact(k, y):
    count, _topology, kind, perm = k.split("-")
    reduced = P.design.sample(2, "chain", kind)
    reduced["reader.yml"] = reduced["reader.yml"].replace(
        b"contents: write", b"contents: " + perm.encode()
    )
    require(
        y["reader.yml"] == reduced["reader.yml"]
        and y["settings.json"] == reduced["settings.json"]
        and y["source.yml"].startswith(reduced["source.yml"]),
        k,
    )
    require(
        y["source.yml"].count(b"      - uses: actions/upload-artifact@v4")
        == int(count) - 1,
        k,
    )
    return kind + "-" + perm, reduced


def call(d, k, cmd, control=None):
    log = d / (k + ".log")
    if control:
        w = d / (k + ".cmd")
        w.write_bytes(control)
    obs = run_process(
        cmd,
        d,
        log,
        w if control else None,
        limit=1800 if control else (1830 if cmd[1] == "verify" else None),
    )
    require(not obs["exit"] and not obs["timeout"], (d.name, k, log.read_text()[-200:]))
    return obs


def prepare(d, b, y):
    d.mkdir()
    for k, blob in y.items():
        (d / k).write_bytes(blob)
    obs = call(
        d,
        "build",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--no-job-limit",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
    )
    smv = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    record = {"model": sha(smv), "mapping": sha(meta), "build_ms": obs["elapsed_ms"]}
    return record, read(meta)


def verify(d, b, k, m, query):
    cmd = [
        str(b),
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--large-bdd-tables",
        "--timeout",
        "1800",
        "--log",
        k + "-solver.log",
        *query,
    ]
    obs = call(d, k, cmd)
    doc = read((d / (k + ".log")).read_bytes())
    log = (d / (k + "-solver.log")).read_bytes()
    require(
        doc["initial_states_nonempty"] is doc["ctl_initial_states_nonempty"] is True
        and doc["status"] == "completed-with-unknown-coverage"
        and b"No deadlock state exists" in log
        and log.count(b"TBV_BDD_CHECKS_FINISHED") == 1,
        k,
    )
    return obs, doc


def base(work, b, tag, y):
    d = work / tag
    row, m = prepare(d, b, y)
    obs, allq = verify(d, b, "all", m, ["--answers-only"])
    results = {a["expression"]: not a["value"] for a in allq["properties"]}
    require(
        allq["answers_only"] is True
        and not allq["witnesses"]
        and len(results) == len(m["properties"]) == len(allq["properties"]),
        "full",
    )
    answers = {
        k: results[expr]
        for k, expr in m["properties"].items()
        if k.startswith("no_delivery_") or k in NAMES
    }
    require(
        len(answers) == 131
        and [answers[k] for k in NAMES]
        == [True, tag.endswith("write"), tag.endswith("write")],
        tag,
    )
    second, trace = verify(d, b, "route", m, ["--property", NAMES[0]])
    require(
        trace["selected_properties"] == {NAMES[0]: m["properties"][NAMES[0]]}
        and trace["properties"]
        == [{"expression": m["properties"][NAMES[0]], "value": False}],
        tag,
    )
    [w] = trace["witnesses"]
    route = receipt(m, w["states"], tag.endswith("write"), "sample")
    xs, us, loops = normalize(w["states"], m)
    require(not loops and len(us) == route[-1], tag)
    row.update(
        queries=obs,
        answers=answers,
        proof=second,
        route=route,
        fixed=replay(d, xs, us, False)[:2],
    )
    return row


def small(work, b):
    allpairs = {}
    for k, y in inventory().items():
        tag, u = compact(k, y)
        require(allpairs.setdefault(tag, u) == u, k)
    require(len(allpairs) == 4, "small")
    return {tag: base(work, b, tag, y) for tag, y in allpairs.items()}


def schedule(jobs, n):
    ids = [v["id"] for v in jobs]
    require(
        len(jobs) == n + 1
        and ids[:2] == ["build", "report1"]
        and ids[-1] == "inspect"
        and set(ids[1:n]) == {f"report{i}" for i in range(1, n)}
        and not jobs[1]["needs"],
        "shape",
    )
    pending = set(range(2, n))
    seen = {ids[1]}
    ordered = []
    while pending:
        ready = [j for j in sorted(pending) if set(jobs[j]["needs"]) <= seen]
        require(ready, "dependency on main or cycle")
        for j in ready:
            pending.remove(j)
            seen.add(ids[j])
            ordered.append(j)
    return ordered


def grow(d, m, orig, tag, n):
    other = read((orig / tag / "pair.smv.map.json").read_bytes())
    [w] = read((orig / tag / "route.log").read_bytes())["witnesses"]
    xs, us, _ = normalize(w["states"], other)

    def rename(row):
        result = {}
        for name, v in row.items():
            dst = re.sub(r"(?<=_j)2(?=_|$)", str(n), name)
            require(dst not in result and dst in m["variables"], (name, dst))
            result[dst] = v
        if row.get("actor") == "3":
            result["actor"] = str(n + 1)
        return result

    pos = next(i for i, x in enumerate(xs) if x["pc_j1"] == "done")
    require(xs[pos]["pc_j2"] == "waiting" and us[pos - 1]["actor"] == "2", "point")
    inputs = [rename(u) for u in us]
    states = [rename(x) for x in xs]
    order = schedule(m["ir"]["jobs"], n)
    inputs[pos:pos] = [{"actor": str(j + 1)} for j in order for _ in range(3)]
    states[pos + 1 : pos + 1] = [states[pos]] * (3 * (n - 2))
    negative = None
    if n == 22 and order != list(range(2, n)):
        bad = inputs.copy()
        bad[pos : pos + 3 * (n - 2)] = [
            {"actor": str(j + 1)} for j in range(2, n) for _ in range(3)
        ]
        xml(d / "wrong.xml", states, bad)
        ctrl = b"read_model -i pair.smv\ngo_bmc\nread_trace wrong.xml\nexecute_partial_traces -e sat 1\nquit -x\n"
        negative = call(d, "wrong", ["NuSMV", "-int"], ctrl)["log"]
        text = (d / "wrong.log").read_text()
        require(
            "Trace is stored at 1 index" in text
            and "Trace could not be completed." in text
            and "Trace was successfully completed." not in text
            and not re.search(r"\b(error|fatal|undefined|aborting)\b", text, re.IGNORECASE),
            "incorrect-order control",
        )
    seed = d / "expand.xml"
    xml(seed, states, inputs)
    control = (
        completion("expand")
        .replace(b"all.smv", b"pair.smv")
        .replace(b"quit -x", b"show_traces -p 4 -o values.xml 2\nquit -x")
    )
    rec = call(d, "extend", ["NuSMV", "-int"], control)
    complete_log((d / "extend.log").read_text(), len(states))
    data = (d / "expand-full.xml").read_bytes()
    ys, vs = frames(data, m, True)
    preserves((states, inputs), (ys, vs))
    require(len(ys) == len(states) and len(vs) == len(inputs), "length")
    nodes = ET.parse(d / "values.xml").findall("node")
    last = {v.attrib["variable"]: v.text for v in nodes[-1].find("state")}
    write = tag.endswith("write")
    require(
        len(nodes) == len(ys)
        and all(last.get(k, v) == v for k, v in ys[-1].items())
        and last["pr_object_restored"] == "TRUE"
        and last["pr_artifact_boundary"]
        == last["pr_object_restored_contents_write"]
        == str(write).upper(),
        "target",
    )
    require(
        all(
            ys[-1][f"pc_j{j}"] == "done" and ys[-1][f"object_{j + 3}"] == "TRUE"
            for j in range(1, n)
        ),
        "helpers",
    )
    route = receipt(m, [{"values": v} for v in ys], write, "sample")
    return {
        "schedule": order,
        "negative": negative,
        "route": route,
        "steps": len(vs),
        "pos": pos,
        "xml": sha(seed.read_bytes()),
        "expanded": sha(data),
        "observation": sha((d / "values.xml").read_bytes()),
        "execution": rec,
    }


def one(d, b, k, y):
    tag, _ = compact(k, y)
    n = int(k.split("-")[0])
    row, m = prepare(d / k, b, y)
    ext = grow(d / k, m, d.parent, tag, n)
    return k, {**row, **ext, "tag": tag}


def check(g, doc):
    refs = doc["compact"]
    cohort = inventory()
    want = {k for k in cohort if k.startswith("10-") == (g == "pilot")}
    require(
        g in ("pilot", "rest")
        and doc["tools"] == TOOLS
        and doc["full"].keys() == want
        and len(refs) == 4,
        g,
    )
    tally = Counter()
    for k, r in doc["full"].items():
        n = int(k.split("-")[0])
        tag, _ = compact(k, cohort[k])
        ref = refs[tag]
        obj, j, z, q, perm, save, take = ref["route"]
        offset = 3 * (n - 2)
        require(
            sorted(r["schedule"]) == list(range(2, n))
            and (r["negative"] is not None) == k.startswith("22-chain-")
            and j == 0
            and q == 2
            and len(ref["answers"]) == 131
            and tag == r["tag"]
            and r["steps"] == take + offset
            and r["route"]
            == [obj, j, z, n, perm, save + offset * (save > r["pos"]), take + offset],
            k,
        )
        require(
            all(
                len(bytes.fromhex(r[f])) == 32
                for f in ("model", "mapping", "xml", "expanded", "observation")
            )
            and r["execution"]["exit"] == 0
            and not r["execution"]["timeout"],
            k,
        )
        tally.update(paths=1, steps=r["steps"])
    print(g, tally, flush=True)


def main(d, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "pilot":
        refs = small(d, b)
    else:
        prev = read((d / "pilot/results.json").read_bytes())
        check("pilot", prev)
        refs = prev["compact"]
    stage = d / g
    stage.mkdir()
    data = {}
    with ThreadPoolExecutor(3) as pool:

        def task(item):
            k, y = item
            return one(stage, b, k, y)

        for k, r in pool.map(
            task,
            [
                (k, y)
                for k, y in inventory().items()
                if k.startswith("10-") == (g == "pilot")
            ],
        ):
            data[k] = r
            print(k, r["steps"], r["execution"]["elapsed_ms"], flush=True)
    doc = {"tools": tools(), "compact": refs, "full": data}
    with (stage / "results.json").open("xb") as out:
        out.write(encode(doc))
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        root, b, g = sys.argv[1:]
        main(Path(root), Path(b).resolve(), g)
