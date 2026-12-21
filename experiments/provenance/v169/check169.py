"""Verify exact producing and receiving steps on the pinned two-upload panel."""

import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design169 import digest, docs, dump, index, need

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import STAGES, commands, model, query, read, run
from score import answer_logs
from trace165 import witness

PIN = "72d8b7973f432407cde88db980a03329dcf4c6d86592a7c444bc477a51c204a1"


def bind(m):
    need(m["primary_property"] == "no_pr_object_restored", "primary")
    jobs = m["ir"]["jobs"]
    need([(j["run"], j["id"]) for j in jobs] == [(0, "send"), (1, "receive")], "jobs")
    targets = {}
    for obj in m["objects"]:
        need(
            obj["job"] == 0 and obj["step"] in (1, 3) and obj["name"] == "parcel",
            "send",
        )
        tag = "old" if obj["step"] == 1 else "new"
        need(tag not in targets, "repeated step")
        targets[tag] = obj["id"]
    need(len(set(targets.values())) == 2, "repeated id")
    histories = m["run_pair"]["object_restorations"]
    receipts = m["object_receipts"]
    need(
        len(histories) == len(set(histories.values())) == len(receipts) == 2,
        "histories",
    )
    spec = dict(zip(("start", "save", "p2", "write"), STAGES, strict=True))
    for tag, oid in targets.items():
        [r] = [r for r in receipts if r["object"] == oid]
        need(
            (r["job"], r["step"], r["destination"]) == (1, 0, "/workspace/inbox"),
            "receiver",
        )
        spec[tag] = histories[r["received"]]
    need(spec["old"] != spec["new"], "repeated history")
    spec["both"] = f"({spec['old']} & {spec['new']})"
    for tag, oid in targets.items():
        spec["wrong_" + tag] = f"({spec[tag]} & (!{oid} | !{oid}_untrusted))"
    return spec, targets


def check_witness(block, m, name, targets):
    hits = witness(block, m, name)
    need(len(hits) == 1, "multiple receipts")
    [_, oid, begin, end] = hits[0]
    if name in targets:
        need(oid == targets[name], "wrong generation")
    return [oid, begin, end]


def one(root, k, r, b, audit):
    d = root / k
    files = docs(*r["params"])
    if not audit:
        d.mkdir()
        for n, data in files.items():
            (d / n).write_bytes(data)
        cmd = [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "objects",
            "--output",
            "pair.smv",
        ]
        dump(d / "build.json", run(cmd, d, "build"))
    need({n: digest((d / n).read_bytes()) for n in files} == r["files"], k)
    if read((d / "build.json").read_bytes())["code"] != 0:
        return {"unknown": "compile"}
    m = read((d / "pair.smv.map.json").read_bytes())
    try:
        query(m, {"question": "external_pr"})
    except ValueError as err:
        prior = str(err)
    else:
        prior = "bound"
    spec, targets = bind(m)
    text = model((d / "pair.smv").read_text(), {"no_cancel": True}, spec)
    control = commands(spec)
    if not audit:
        (d / "query.smv").write_text(text)
        (d / "commands").write_bytes(control)
        dump(
            d / "exit.json",
            {
                "ctl": run(["NuSMV", "-dynamic", "-ctt", "query.smv"], d, "ctl"),
                "bdd": run(["NuSMV", "-dynamic", "-int"], d, "bdd", control),
            },
        )
    need(
        (d / "query.smv").read_text() == text
        and (d / "commands").read_bytes() == control,
        "queries",
    )
    rc = read((d / "exit.json").read_bytes())
    if rc["ctl"]["code"] != 0 or rc["bdd"]["code"] != 0:
        return {"unknown": "solver"}
    ans, blocks = answer_logs(
        (d / "ctl.log").read_text(), (d / "bdd.log").read_text(), spec
    )
    evidence = {
        n: check_witness(blocks[n], m, n, targets)
        for n in ["old", "new", "p2", "write"]
        if ans[n]
    }
    return {
        "prior": prior,
        "answers": ans,
        "evidence": evidence,
        "hashes": {f.name: digest(f.read_bytes()) for f in d.iterdir()},
    }


def main(src, d, b, audit):
    blob = src.read_bytes()
    need(digest(blob) == PIN, "pin")
    plan = read(blob)
    need(plan == index(), "reference")
    if not audit:
        d.mkdir()

    def trial(k):
        try:
            return one(d, k, plan[k], b, audit)
        except (KeyError, ValueError) as e:
            return {"unknown": str(e)}

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(plan, pool.map(trial, plan), strict=True))
    counts = Counter()
    mismatch = []
    unknown = {}
    for k, r in rows.items():
        if "unknown" in r:
            unknown[k] = r["unknown"]
            continue
        a = r["answers"]
        counts["checked"] += 1
        counts["prior_binding_rejected"] += r["prior"] == "binding"
        counts["both_possible_separately"] += a["old"] and a["new"]
        counts["witnesses"] += len(r["evidence"])
        for n, yes in a.items():
            counts[n] += yes
        if a != plan[k]["expected"]:
            mismatch.append(k)
    report = {
        "binary": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "reference": PIN,
        "counts": counts,
        "mismatch": mismatch,
        "unknown": unknown,
    }
    for p, value in [(d / "rows.json", rows), (d / "results.json", report)]:
        if not audit:
            dump(p, value)
        need(read(p.read_bytes()) == value, p)
    print(counts, "unknown", Counter(unknown.values()), "mismatch", mismatch)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]).resolve(),
        "--audit" in sys.argv,
    )
