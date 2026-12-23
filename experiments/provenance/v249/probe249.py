"""Test same-execution and same-generation delivery in the bounded three-writer panel."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from order249 import count, encode, reference, require, sha
from recount247 import data
from routes247 import bind, dump, parse, read, registry, run
from trace165 import decode, step, witness

PIN = "08b37b5be046195c6b15c7693ded79ef06e978cb3887c185497a4def9f7fdbdb"


def instrument(raw, m, routes):
    head, sep, tail = raw.decode().partition("CTLSPEC NAME ")
    require(sep and all(s.startswith(sep) for s in (sep + tail).splitlines()), "shape")
    defs = {}
    props = {}
    bindings = [bind(m, q) for q, _ in routes]
    for i, ((q, _), (o, _, h, _)) in enumerate(zip(routes, bindings, strict=True)):
        receiver = q["to_job"]
        names = [
            v[2]
            for (p, _), v in zip(routes, bindings, strict=True)
            if p["to_job"] == receiver
        ]
        require(len(names) == 3 and h in names, "receiver")
        c = f"e249_{i}_"
        defs.update(
            {
                c + "c": f"pr_outcome_saved & {o} & {o}_untrusted",
                c + "d": f"pr_outcome_sent & {o} & {o}_untrusted",
                c + "receiver": " | ".join(names),
                c + "same": h,
                c + "other": f"pr_outcome_end & {c}receiver & !{h}",
            }
        )
        props.update(
            {
                c + "saved": "AG !" + c + "c",
                c + "any": "AG !" + c + "receiver",
                c + "ordered": f"AG !({c}c & EF {c}receiver)",
                c + "end": f"AG !({c}d & EF {c}receiver)",
                c + "route": "AG !" + c + "same",
                c + "replaced": f"AG !({c}c & EF {c}other)",
            }
        )
    return (
        (
            head
            + "DEFINE\n"
            + "".join(f"  {n} := ({v});\n" for n, v in defs.items())
            + "CTLSPEC FALSE;\n"
            + "".join("CTLSPEC " + q + ";\n" for q in props.values())
        ).encode(),
        props,
        bindings,
    )


def replacement(m, block, q, binding, n):
    src, _, history, _ = binding
    xs, us = decode(block)
    [hit] = witness(block, m, "p2")
    label, oid, save1, restore1 = hit
    start = save1 - 1
    end = restore1 - 1
    checkpoint = next(i for i, x in enumerate(xs) if x[n + "c"] == "TRUE")
    original = next(i for i, x in enumerate(xs) if x[src] == "TRUE")
    [o] = [t for t in m["objects"] if t["id"] == src]
    [other] = [t for t in m["objects"] if t["id"] == oid]
    [rec] = [
        t
        for t in m["object_receipts"]
        if t["object"] == oid and m["ir"]["jobs"][t["job"]]["id"] == q["to_job"]
    ]
    require(
        o["name"] == other["name"] == q["name"]
        and label == "path_" + q["to_job"] + "_" + m["ir"]["jobs"][other["job"]]["id"],
        "different receiver",
    )
    require(
        0 < original <= checkpoint < start < end
        and oid != src
        and xs[-1][n + "other"] == "TRUE",
        "delivery order",
    )
    step(xs, us, original, o["job"], o["step"])
    lost = next(i for i in range(checkpoint + 1, len(xs)) if xs[i][src] == "FALSE")
    require(
        lost <= start
        and all(x[src] == "FALSE" for x in xs[lost:])
        and all(x[history] == "FALSE" for x in xs),
        "replacement",
    )
    [writer] = [t for t in m["objects"] if t["job"] == int(us[lost - 1]["actor"]) - 1]
    require(
        us[lost - 1][f"artifact_delete_j{writer['job']}_s1"] == "TRUE"
        and xs[lost][writer["id"]] == "TRUE",
        "delete input",
    )
    choice = us[end - 1][f"choice_j{rec['job']}_s{rec['step']}"]
    require(int(choice) == 1 + m["objects"].index(other), "slot")
    return [
        original,
        checkpoint,
        lost,
        start,
        end,
        m["ir"]["jobs"][writer["job"]]["id"],
        m["ir"]["jobs"][other["job"]]["id"],
    ]


def one(src, d, k, ref, target, audit):
    with zipfile.ZipFile(src / (k + ".zip")) as z:
        raw = z.read("pair.smv")
        require(
            sha(raw) == target[0]
            and all(sha(z.read(n)) == v for n, v in ref["sha"].items()),
            "same inputs",
        )
        m = read(z.read("pair.smv.map.json"))
        probe, props, bindings = instrument(raw, m, ref["routes"])
    path = d / (k + ".zip")
    cmd = ["NuSMV", "-dynamic", "-ctt", "probe.smv"]
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            (wd / "probe.smv").write_bytes(probe)
            dump(wd / "call.json", run(cmd, wd, "ctl"))
            with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        call = read(z.read("call.json"))
        require(
            z.read("probe.smv") == probe and call["cmd"] == cmd and call["code"] == 0,
            "solver",
        )
        log = z.read("ctl.log")
    vals, blocks = parse(log.decode(), {"properties": props})
    answers = []
    traces = {}
    for i, ((q, _), binding) in enumerate(zip(ref["routes"], bindings, strict=True)):
        prefix = f"e249_{i}_"
        a = {tag: vals[prefix + tag] for tag in ("ordered", "end", "route", "replaced")}
        a["separate"] = vals[prefix + "any"] and vals[prefix + "saved"]
        require(a["route"] == target[2][i]["restore"], "base")
        if a["replaced"]:
            traces[str(i)] = replacement(
                m, blocks[prefix + "replaced"], q, binding, prefix
            )
        answers.append(a)
    return {
        "answers": answers,
        "traces": traces,
        "probe": sha(probe),
        "log": sha(log),
        "model": sha(raw),
    }


def main(src, d, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = registry()
    meta, target = data()
    require(meta["solver"] == sha(Path(shutil.which("NuSMV")).read_bytes()), "solver")
    predictions = reference()
    require(sha(encode(predictions)) == PIN, "pin")
    keys = sorted(predictions)
    if pilot:
        keys = ["C-000", "C-123", "C-143", "C-444"]
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(8) as pool:
        results = dict(
            zip(
                keys,
                pool.map(lambda k: one(src, d, k, ref[k], target[k], audit), keys),
                strict=True,
            )
        )
    if not audit:
        dump(d / "results.json", results)
    require(
        results == read((d / "results.json").read_bytes())
        and results.keys() == {p.stem for p in d.glob("*.zip")},
        "record",
    )
    print(
        count({k: r["answers"] for k, r in results.items()}),
        "different",
        sum(r["answers"] != predictions[k] for k, r in results.items()),
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
