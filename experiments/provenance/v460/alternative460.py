"""Reconstruct source-specific alternatives on identical workflows and constrained initial states."""

import resource
import shutil
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v264", "v450", "v433")]
from proof450 import NAME, PINS, proof, sample
from traces264 import complete_log, completion, frames, preserves, xml
from trial433 import dump, read, require, run, run_process, sha

PIN = "7341268ee707afeccb2c2cab2adcb26bebece46fde98951d87b739b414f8a941"
TOOLS = [(D.parent / "v456/compiler.sha256").read_text().strip(), PINS[1]]


def expected():
    doc = (D.parent / "v458/expected.json").read_bytes()
    require(sha(doc) == PIN, "expected")
    return read(doc)["rows"]


def result(x):
    return "failure" if "failed" in [x["pc_j0"], x["pc_j1"]] else "success"


def freely(d, k, m, raw, meta, b, expect):
    prefix, mark, tail = raw.partition(b"CTLSPEC NAME ")
    fixed = prefix + b"INIT send_write_tokens = TRUE\n" + mark + tail
    (d / "model.smv").write_bytes(fixed)
    (d / "model.smv.map.json").write_bytes(meta)
    args = [
        str(b),
        "verify",
        "model.smv",
        "--property",
        NAME,
        "--job-order",
        "--monolithic",
        "--timeout",
        "90",
        "--log",
        "verification.log",
    ]
    f = d / "call.json"
    r = run_process(args, d, f, limit=100)
    require(
        r["exit"] == 0 and not r["timeout"], (k, "invocation", f.read_text()[-190:])
    )
    report = read(f.read_bytes())
    require(
        report["initial_states_nonempty"]
        is report["ctl_initial_states_nonempty"]
        is True
        and report["status"] == "completed-with-unknown-coverage"
        and report["properties"]
        == [{"expression": m["properties"][NAME], "value": False}],
        k,
    )
    [w] = report["witnesses"]
    states = w["states"]
    data = proof(d, fixed, m, states, k)
    take = data["take"]
    end = states[take]["values"]
    jobs = m["ir"]["jobs"]
    i = data["from"]
    j = data["to"]
    a = jobs[i]["permissions"]["contents"]
    y = jobs[j]["permissions"]["contents"]
    require(end["send_write_tokens"] == "TRUE" and end["fork_r0"] == "TRUE", k)
    actual = {
        "from": i,
        "to": j,
        "gain": end["pr_artifact_boundary"] == "TRUE",
        "object": f"object_{i}",
        "producer_effective_write": a == "write",
        "receiver_effective_write": y == "write",
        "producer_requested": a,
        "send_write_tokens": True,
        "b_saved": any(s["values"]["object_1"] == "TRUE" for s in states),
        "sender_result": result(end),
    }
    require(
        all(v == "either" or actual[n] == v for n, v in expect["must"].items()),
        (k, actual),
    )
    if k.startswith("ba-"):
        created = next(
            t for t, s in enumerate(states) if s["values"]["object_1"] == "TRUE"
        )
        removed = next(
            t
            for t, s in enumerate(states)
            if t > created and s["values"]["object_1"] == "FALSE"
        )
        require(
            created < removed < data["save"]
            and states[removed]["values"]["artifact_pending_j0_s1"] == "TRUE",
            k,
        )
        data["prior_generation"] = [created, removed]
    return {
        "observed": actual,
        "proof": data,
        "modified": sha(fixed),
        "record": r["log"],
    }


def actions(plan):
    us = []
    seen = set()
    observations = []

    def apply(i, ok=True):
        us.append({"actor": str(i + 1), "operation_success": str(ok).upper()})

    for op, live in plan["operations_and_live"]:
        j, part = op.split(":")
        i = "ab".index(j)
        if j not in seen:
            require(part.startswith("prepare"), op)
            seen.add(j)
            apply(i)
        apply(i, part != "prepare_failed")
        if part == "delete":
            us[-1][f"artifact_delete_j{i}_s1"] = "TRUE"
        if part == "prepare_failed":
            apply(i)
        observations.append((len(us), live))
    rc = plan["receipt"]
    apply(rc["to"])
    apply(rc["to"])
    us[-1][f"choice_j{rc['to']}_s0"] = str(rc["from"] + 1)
    return us, observations


def construct(d, m, name, plan):
    actions0, points = actions(plan)
    i = plan["receipt"]["from"]
    j = plan["receipt"]["to"]
    [receipt] = [
        r
        for r in m["object_receipts"]
        if r["job"] == j and r["object"] == f"object_{i}"
    ]
    complete = None
    runs = []
    for tok in ("FALSE", "TRUE"):
        tag = name + tok
        root = ET.fromstring(xml(actions0 if complete is None else complete, 0, None))
        ET.SubElement(
            root.find("node/state"), "value", variable="send_write_tokens"
        ).text = tok
        seed = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        (d / f"{tag}.xml").write_bytes(seed)
        cmd = completion(tag).replace(
            b"quit -x", f"show_traces -p 4 -o {tag}-defs.xml 2\nquit -x".encode()
        )
        r = run(["NuSMV", "-int"], d, tag, cmd)
        txt = (d / f"{tag}.log").read_text()
        require(r["code"] == 0, (d.name, tag, txt[-200:]))
        complete_log(txt, len(actions0) + 1)
        doc = (d / f"{tag}-full.xml").read_bytes()
        xs, us = frames(doc, m, True)
        preserves(frames(seed, m, False), (xs, us))
        if complete is None:
            complete = us
        require(
            us == complete and all(x["send_write_tokens"] == tok for x in xs), "token"
        )
        for t, live in points:
            require(
                [a for q, a in enumerate("ab") if xs[t][f"object_{q}"] == "TRUE"]
                == ([live] if live else []),
                (tag, t, live),
            )
        end = xs[-1]
        require(
            result(end) == plan["sender_result"]
            and end[receipt["received"] + "_pr_restored"] == "TRUE"
            and end[f"pc_j{j}"] == "done",
            (tag, "restore"),
        )
        nodes = ET.parse(d / f"{tag}-defs.xml").findall("node")
        last = {v.attrib["variable"]: v.text for v in nodes[-1].find("state")}
        require(
            len(nodes) == len(xs) and all(last.get(n, v) == v for n, v in end.items()),
            tag,
        )
        require(
            last["pr_object_restored_contents_write"] == "TRUE"
            and last["pr_artifact_boundary"] == str(tok == "FALSE" or i == 0).upper(),
            tag,
        )
        runs.append(
            [
                tok,
                last["pr_artifact_boundary"],
                sha(seed),
                sha(doc),
                sha(txt.encode()),
                len(us),
            ]
        )
    return runs


def check(doc):
    ref = expected()
    require(
        doc["rows"].keys() == ref.keys()
        and doc["tools"] == TOOLS
        and doc["expected"] == PIN,
        "cohort",
    )
    totals = Counter()
    for k, r in doc["rows"].items():
        main = r["fresh"]
        obs = main["observed"]
        want = ref[k]["must"]
        require(
            obs.keys() == want.keys()
            and all(v == "either" or obs[n] == v for n, v in want.items()),
            k,
        )
        path = main["proof"]
        require(
            path["from"] == 0
            and path["to"] == obs["to"]
            and 0 < path["save"] < path["take"]
            and len(bytes.fromhex(path["xml"])) == 32,
            "proof",
        )
        if k.startswith("ba-"):
            created, removed = path["prior_generation"]
            require(0 < created < removed < path["save"], k)
        totals["fresh"] += 1
        totals[obs["sender_result"]] += 1
        totals["b_saved"] += obs["b_saved"]
        for name in "ab":
            seq = r[name]
            require(
                [v[:2] for v in seq]
                == [["FALSE", "TRUE"], ["TRUE", "TRUE" if name == "a" else "FALSE"]],
                k,
            )
            for v in seq:
                require(
                    all(len(bytes.fromhex(h)) == 32 for h in v[2:5])
                    and v[5] == len(actions(ref[k]["constructed_" + name])[0]),
                    k,
                )
                totals["fixed"] += 1
                totals["steps"] += v[5]
    print(totals)


def execute(root, archive, b):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    ref = expected()
    models = {**sample("pilot"), **sample("rest")}
    root.mkdir()
    rows = {}
    for k in sorted(ref, key=lambda n: n != "free-RN-110-SFrw-u"):
        d = root / k
        d.mkdir()
        g, m, h, _ = models[k]
        src = archive / g / k
        raw = (src / "pair.smv").read_bytes()
        meta = (src / "pair.smv.map.json").read_bytes()
        require(sha(raw) == m and sha(meta) == h, k)
        (d / "all.smv").write_bytes(raw)
        manifest = read(meta)
        rows[k] = {"fresh": freely(d, k, manifest, raw, meta, b, ref[k])}
        for name in "ab":
            rows[k][name] = construct(d, manifest, name, ref[k]["constructed_" + name])
        print(k, rows[k]["fresh"]["observed"], flush=True)
    doc = {"rows": rows, "tools": TOOLS, "expected": PIN}
    dump(root / "results.json", doc)
    check(doc)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        execute(*(Path(p).resolve() for p in sys.argv[1:]))
    else:
        check(read((D / "results.json").read_bytes()))
