"""Auxiliary checks independent of the recorded SAT labels for four-job fixtures."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from xml.etree import ElementTree as ET
import sys, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v96"), str(V / "v83")]
from stretch import read, emit, require, digest, check_solver, create
from replay import domains, execute, certify
from receipt77 import named, assess, recipes

H = "pr_placement_contents_write"


def lemma(d, m, obj, audit):
    terms = dict(initial="TRUE", strong=f"({H} | {obj})")
    if not audit:
        d.mkdir()
        emit(d / "row.json", named.check(d, m, terms, "sat", 12, 180, True))
    r = read(d / "row.json")
    require(r["terms"] == terms, "terms")
    recipes.parse((d / "commands").read_text(), terms.keys(), 12, True)
    values = assess.verify_direct(d, m, terms, True)
    return dict(
        values=values,
        proved=values == dict(initial="reach", strong="unreachable"),
        log=r["log"],
    )


def evidence(xml, m, doc, p, receiver, steps):
    fields = domains(m)
    obj = p["receipt"]["object"]
    [member] = [v for v in doc["members"] if v["object"] == obj]
    [r] = [v for v in doc["member_receipts"] if v["received"] == p["member_receipt"]]
    marker = r["scoped_write"]["contents"]
    file = p["file"]
    saved_at = (int(obj.split("_")[-1]) + 1) * 3
    n = 0
    final = False
    for _, node in ET.iterparse(xml):
        if node.tag != "node":
            continue
        s = node.findall("state")
        t = node.findall("input")
        require(len(s) == 1 and len(t) == int(n < steps), "structure")
        for part in s + t:
            v = {val.get("variable"): val.text for val in part}
            require(
                len(v) == len(part)
                and fields[part.tag] <= v.keys()
                and int(part.get("id")) == n + 1 + int(part.tag == "input"),
                "frame",
            )
            if part.tag == "input":
                expected = 1 if n < 3 else 2 if n < 6 else receiver + 1
                require(v["actor"] == str(expected) and v["cancel_job"] == "0", "order")
                continue
            require(v[H] in ("TRUE", "FALSE"), "target")
            if n < steps:
                require(v[H] == "FALSE", "early")
            if n == saved_at:
                saved = all(
                    v[key] == "TRUE"
                    for key in (obj, member["presence"], member["origin"])
                )
            if n == steps:
                final = v[H] == "TRUE"
                if final:
                    require(
                        saved
                        and all(
                            v[key] == "TRUE"
                            for key in [
                                obj,
                                member["presence"],
                                member["origin"],
                                file,
                                file + "_shared",
                                p["placed"],
                                p["pr_placed"],
                                r["received"],
                                r["untrusted"],
                                marker,
                                "pr_placement_context",
                                "pr_placement",
                            ]
                        ),
                        "joint",
                    )
        n += 1
        node.clear()
    require(n == steps + 1, "complete")
    return final


def trial(s, d, archive, k, audit):
    m = s / "models" / k / "pair.smv"
    j = m.with_suffix(".smv.map.json")
    require(
        digest(m) == archive[k]["model"] and digest(j) == archive[k]["mapping"],
        "source",
    )
    doc = read(j)
    jobs = doc["ir"]["jobs"]
    [p] = [
        p
        for p in doc["run_pair"]["placements"]
        if jobs[p["receipt"]["job"]]["permissions"]["contents"] == "write"
    ]
    r = p["receipt"]
    require(
        doc["primary_property"] == "no_" + H
        and len(jobs) == 4
        and len(jobs[0]["steps"]) == len(jobs[1]["steps"]) == 2,
        "shape",
    )
    receiver = r["job"]
    at = r["step"]
    choice = int(r["object"].split("_")[-1]) + 1
    if not audit:
        d.mkdir()
    proof = lemma(d / "proof", m, r["object"], audit)
    prefix = f"read_model -i {m.resolve()}\ngo_bmc\n"
    sim = prefix + "bmc_pick_state\n"
    for a in (1, 2):
        sim += f'bmc_inc_simulate -k 3 -t "actor = {a} & cancel_job = 0"\n'
    sim += f'bmc_inc_simulate -k {at + 2} -t "actor = {receiver + 1} & cancel_job = 0 & (pc_j{receiver} = s{at} -> choice_j{receiver}_s{at} = {choice})"\nshow_traces -o trace.xml -p 4\nquit -x\n'
    _, a = execute(d, "simulate", sim, 480, audit)
    row = dict(proof=proof, sim=a, hit=False)
    if not a["exit"] and not a["timeout"]:
        xml = d / "trace.xml"
        ok = evidence(xml, m, doc, p, receiver, 8 + at)
        replay = (
            prefix
            + "echo BEGIN\nread_trace trace.xml\nexecute_traces -v -e sat\necho COMPLETE\nquit -x\n"
        )
        log, b = execute(d, "replay", replay, 480, audit)
        valid = certify.accepts(log, b, 8 + at)
        row.update(xml=digest(xml), valid=valid, checked=b, hit=valid and ok)
    require(not (row["hit"] and proof["proved"]), "conflict")
    return row


def main(a):
    check_solver()
    s = a.source
    require(
        digest(s / "plan.json")
        == "a56dd64f622c4b82289b7ed6d85af85a8f85227e4e2c14da317f5c9cab6ba9ff"
        and read(s / "plan.json") == {k: r for k, (f, r) in create()},
        "inputs",
    )
    require(
        digest(s / "models/rows.json")
        == "18c02b8cd3f6aad7c462cf75c671fd3ce78b603fefafbd694608513c24a88210",
        "archive",
    )
    archive = read(s / "models/rows.json")
    d = a.root / ("pilot" if a.small else "grid")
    if not a.audit:
        d.mkdir(parents=True)
    keys = sorted(
        [
            k
            for k in archive
            if not a.small
            or k.startswith(("000-w056", "000-w024", "016-w052", "016-w036"))
        ],
        reverse=True,
    )
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        jobs = {pool.submit(trial, s, d / k, archive, k, a.audit): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            rows[jobs[f]] = f.result()
            if i % 8 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(d / "rows.json", rows)
    print(len(rows), Counter((v["proof"]["proved"], v["hit"]) for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
