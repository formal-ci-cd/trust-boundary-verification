"""Diagnose placement reachability in the fixed synthetic suite."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, argparse, time, json

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in (92, 95, 100)]
from joint import (
    check_solver,
    read,
    emit,
    digest,
    require,
    build,
    entries,
    verify,
    upstream,
    generate,
    sibling,
    sha,
)
from experiment import solve
import parallel, revisions

NAMES = [
    "pr_placement_context",
    "pr_member_available",
    "pr_placement",
    "pr_placement_contents_write",
]


def suite(section):
    if section == "base":
        store = {k: r["expected"]["save"] for k, r in generate().items()}
        store.update({k: r["expected"]["saved"] for k, r in upstream.design()})
        store.update(
            {
                k: r["x"]["create"] and r["x"]["save"] and r["mode"] != "absent"
                for k, r in sibling.design()
            }
        )
        for k, f, args, (_, pr, write) in entries():
            sender = json.loads(f["settings.json"])["runs"][0]
            external = sender["event"] == "pull_request" and sender["fork"]
            yield k, f, args, [external, external and store[k], pr, write]
    elif section == "revision":
        for k, r in revisions.design():
            f = revisions.data(r["x"])
            x = r["x"]
            for i, old in enumerate(("old", "new")):
                saved = (
                    x["first"]
                    if i == 0
                    else x["second"] and (not x["first"] or x["overwrite"])
                )
                pr = r["expected"][old]
                yield (
                    k + "-" + str(i),
                    f,
                    [
                        "--require-artifact-selection",
                        "--trace-lineage",
                        f"object_{i}:sample.txt",
                        "--lineage-receipt",
                        "1:0",
                    ],
                    [True, saved, pr, pr and x["write"]],
                )
    elif section == "jobs":
        for k, r in parallel.design():
            x = r["x"]
            external = x["origin"] == "fork"
            for bits in parallel.BITS:
                sig = "".join(str(int(v)) for v in bits)
                raw = parallel.inputs(x, bits)
                for i, t in enumerate(("left", "right")):
                    pr = r["options"][sig]["answers"][t]
                    yield (
                        f"{k}-{sig}-{i}",
                        raw,
                        [
                            "--trace-lineage",
                            f"object_{i}:sample.txt",
                            "--lineage-receipt",
                            f"{i + 2}:0",
                        ],
                        [external, external and bits[i], pr, pr and x["rights"][i]],
                    )


def unpack(section):
    inputs = {}
    plan = {}
    for k, f, args, answers in suite(section):
        inputs[k] = (f, args)
        require(k not in plan and answers == sorted(answers, reverse=True), "ordered")
        plan[k] = dict(
            files={n: sha(v) for n, v in f.items()},
            args=args,
            expected=["reach" if h else "unreachable" for h in answers],
        )
    require(len(plan) == dict(base=3744, revision=384, jobs=3072)[section], "counts")
    return inputs, plan


def extract(data):
    if (
        data.get("ctl_initial_states_nonempty") is not True
        or data.get("initial_states_nonempty") is not True
        or data.get("exit_code") != 0
        or not data.get("status", "").startswith("completed-")
    ):
        return ["unknown"] * 4
    out = []
    for n in NAMES:
        values = [
            q["value"] for q in data["properties"] if q["expression"] == "AG !" + n
        ]
        if len(values) != 1 or type(values[0]) is not bool:
            return ["unknown"] * 4
        out.append("unreachable" if values[0] else "reach")
    return out


def trial(b, out, inputs, audit):
    f, args = inputs
    doc = build(b, out, f, audit, [*args, "--trace-pr-placement", "stages"])
    require(
        isinstance(doc, dict)
        and doc["primary_property"] == "no_pr_placement"
        and all(doc["properties"]["no_" + n] == "AG !" + n for n in NAMES),
        "map",
    )
    m = out / "pair.smv"
    normal = verify(b, m, out / "ctl", "ctl", 200, audit)
    decoded = (
        extract(read(out / "ctl/answer.json"))
        if normal["answer"] != "unknown"
        else ["unknown"] * 4
    )
    q = {"initial": "TRUE", **{s: s for s in NAMES}}
    other = solve(out / "coi", m, q, "backward", 200, audit)
    alt = (
        [other["answer"][s] for s in NAMES]
        if other["answer"]["initial"] == "reach"
        else ["unknown"] * 4
    )
    return dict(
        full=decoded,
        reduced=alt,
        aggregate=normal["answer"],
        model=digest(m),
        mapping=digest(out / "pair.smv.map.json"),
        ctl=normal["log"],
        coi=other["log"],
    )


def main(a):
    check_solver()
    b = a.binary.resolve()
    d = a.root
    if a.section == "freeze":
        plan = {section: unpack(section)[1] for section in ("base", "revision", "jobs")}
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"), digest(b))
        return
    inputs, plan = unpack(a.section)
    require(
        digest(d / "plan.json") == a.pin
        and read(d / "plan.json")[a.section] == plan
        and digest(b) == a.build,
        "pins",
    )
    out = d / (("pilot-" if a.small else "") + a.section)
    if not a.audit:
        out.mkdir()
    keys = list(plan)
    if a.small:
        keys = list({(k[0], tuple(x["expected"])): k for k, x in plan.items()}.values())
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(trial, b, out / k, inputs[k], a.audit): k for k in keys}
        for i, future in enumerate(as_completed(jobs), 1):
            k = jobs[future]
            row = future.result()
            row["agree"] = row["full"] == row["reduced"] == plan[k]["expected"]
            rows[k] = row
            if i % 64 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(x["agree"] for x in rows.values()),
                    flush=True,
                )
    emit(out / "rows.json", rows)
    print(a.section, len(rows), Counter(x["agree"] for x in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("section", choices=["base", "revision", "jobs", "freeze"])
    for k in ("small", "audit"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--pin")
    p.add_argument("--build")
    main(p.parse_args())
