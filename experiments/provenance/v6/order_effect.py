"""Availability only. Select the first known receipt in each anonymous example.
Do not infer a negative result for a different schedule or another pair of jobs.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from long_order import check, pack, read, sha
from previous import lines, lookup, objects, reconstruct, translate
from records import data, steps
from swap import compose, plan
from swapped_trace import replay

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v5"))
from fold import reduce_model, specialized
from fold_audit import audit


def project(text, rec):
    base, tail = text.split("\nVAR\n  v3_seen_", 1)
    constraints = tail.split("  v3_wrong_order := ")[1].split(";\n", 1)[1]
    check(
        constraints.startswith(
            "\nTRANS cancel_job = 0\nTRANS operation_success\nTRANS actor = case"
        ),
        "specialization",
    )
    scheduler = constraints.splitlines()
    check(
        scheduler[3].endswith("esac")
        and all(a.startswith("INVAR !object_") for a in scheduler[4:]),
        "other constraints",
    )
    machine = objects.project(base)
    check("object_receipt_" not in machine and "v3_seen_" not in machine, "feedback")
    names = [rec, rec + "_untrusted"]
    obs = "\nVAR\n" + "".join("  " + name + " : boolean;\n" for name in names) + "ASSIGN\n"
    for name in names:
        check(
            base.count(f"  {name} : boolean;") == 1
            and base.count(f"  init({name}) := FALSE;") == 1,
            "declaration",
        )
        start = base.index("  next(" + name + ") := case\n")
        obs += f"  init({name}) := FALSE;\n" + base[start : base.index("  esac;\n", start) + 8]
    return machine + obs + "\n" + "\n".join(scheduler[4:]) + "\n"


def select(d, id, row, stats):
    folder, h, k, _path = lookup(d, id, row)
    check(h == stats["log"], "saved trace")
    with tarfile.open(folder) as archive:
        raw = archive.extractfile("./" + id + "/solver.log").read()
    check(hashlib.sha256(raw).hexdigest() == h, "raw")
    hit = next(s for s in steps(raw, k) if s["v3_received"] == "TRUE")
    candidates = [
        x for x, v in stats["graph"]["entries"].items() if v == "C.unordered" and hit[x] == "TRUE"
    ]
    return min(candidates, key=lambda s: int(s.rsplit("_", 1)[1]))


def ancestors(m, p, r):
    req = []
    jobs = m["ir"]["jobs"]
    seen = set()

    def add(j):
        if j in req:
            return
        check(j not in seen, "cycle")
        seen.add(j)
        for name in jobs[j]["needs"]:
            parents = [
                i for i, x in enumerate(jobs) if x["run"] == jobs[j]["run"] and x["id"] == name
            ]
            check(parents, "unknown dependency")
            for parent in parents:
                add(parent)
        req.append(j)

    add(p)
    add(r)
    return [j for j in req if j not in [p, r]]


def formula(k):
    return f"""read_model -i model.smv
go_bmc
echo START
check_ltlspec_bmc_onepb -p "G !test_change" -k {k} -l X
echo END
quit
""".encode()


def make(m, text, info):
    active = sorted(set(info["prefix"] + [info["owner"], info["reader"]]))
    small, excluded, stats = reduce_model(text, active)
    check(audit(specialized(text, active), small) == stats, "simplification")
    check(info["source"] not in excluded, "wrong source")
    reduced = project(small, info["receipt"])
    model, _ = compose(reduced, info)
    return model, len(info["prefix"]) + 2, stats


def answer(model, info, log, code):
    raw = log.decode().replace("NuSMV > ", "")
    k = len(info["prefix"]) + 2
    if code or re.search(
        r"error|undefined|unknown command|cannot assign|aborting|not well typed", raw, re.IGNORECASE
    ):
        return {"status": "unknown"}
    check(re.findall(r"^(START|END) *$", raw, re.MULTILINE) == ["START", "END"], "markers")
    if (
        f"-- no counterexample found with bound {k} and no loop" in raw
        and "-- specification" not in raw
    ):
        return {"status": "no-witness"}
    result = replay(model, info, log, "test_change")
    return dict(status="present", **result)


def controls(binary, d, source):
    d.mkdir()
    outcome = Counter()
    for index, wd in enumerate(sorted(source.iterdir())):
        meta = read(wd / "summary.json")
        if meta["info"]["receipt"] == "FALSE":
            continue
        root = d / str(index)
        root.mkdir()
        m = read(wd / "observed.smv.map.json")
        text = objects.questions(m, (wd / "observed.smv").read_text())[0]
        model, k, _stats = make(m, text, meta["info"])
        (root / "model.smv").write_text(model)
        p = subprocess.run(
            ["NuSMV", "-int"],
            input=formula(k),
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=60,
            check=False,
        )
        (root / "solver.log").write_bytes(p.stdout)
        res = answer(model, meta["info"], p.stdout, p.returncode)
        check(
            res["status"] == ("present" if meta["bdd"]["answers"]["change"] else "no-witness"),
            "discrepancy",
        )
        outcome[res["status"]] += 1
    print(outcome)
    check(outcome["present"] == 4 and outcome["no-witness"] >= 8, "calibration")


def prepare(root, d):
    prev = Path("outputs/provenance-v5")
    v3 = Path("outputs/provenance-v3")
    source = read(root / "previous.json")
    initial = read(prev / "c5/initial.json")["object"]
    scenarios = lines(v3 / "accepted/rows.jsonl")
    targets = {
        k for k, r in source.items() if "C.unordered" in r.get("witness", {}).get("labels", [])
    }
    check(len(targets) == 19, "targets")
    d.mkdir()
    entries = {}
    for n, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v3):
        i = str(n)
        if i not in targets:
            continue
        result = select(prev, i, initial[i], source[i])
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            for f, p in files.items():
                shutil.copyfile(p, wd / f)
            m, raw = translate(
                (prev / "five").resolve(),
                wd,
                name,
                scenarios[n],
                ["--trace-object-receipts"],
                solver=True,
            )
            src = objects.questions(m, raw)[0]
            check(hashlib.sha256(src.encode()).hexdigest() == initial[i]["model"], "prior model")
        [r] = [x for x in m["object_receipts"] if x["received"] == result]
        [o] = [x for x in m["objects"] if x["id"] == r["object"]]
        info = plan(m, src, o, r["job"], r["step"], ancestors(m, o["job"], r["job"]))
        model, k, stats = make(m, src, info)
        f = d / (i + ".smv")
        f.write_text(model)
        (d / (i + ".in")).write_bytes(formula(k))
        entries[i] = {
            "info": info,
            "k": k,
            "stats": stats,
            "source": initial[i]["model"],
            "sha": sha(f),
        }
        print(len(entries), k, len(model), flush=True)
    check(set(entries) == targets, "missing")
    (d / "metadata.json").write_text(json.dumps(entries, indent=2))
    indices = sorted(entries, key=lambda i: -(d / (i + ".smv")).stat().st_size)
    (d / "order").write_text("".join(i + "\n" for i in indices))
    pack(
        d,
        [
            d / "order",
            d / "metadata.json",
            *[d / (i + ".smv") for i in indices],
            *[d / (i + ".in") for i in indices],
        ],
    )


def finish(d):
    entries = read(d / "metadata.json")
    ids = (d / "order").read_text().split()
    check(len(ids) == len(entries) == 19 and set(ids) == entries.keys(), "cohort")
    manifest = [
        d / "order",
        d / "metadata.json",
        *[d / (i + ".smv") for i in ids],
        *[d / (i + ".in") for i in ids],
    ]
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in manifest),
        "identity",
    )
    results = {}
    for i, raw, meta in data(d, ids):
        row = entries[i]
        p = d / (i + ".smv")
        check(
            sha(p) == row["sha"] and (d / (i + ".in")).read_bytes() == formula(row["k"]),
            "changed input",
        )
        results[i] = dict(**meta, **answer(p.read_text(), row["info"], raw, meta["exit"]))
    active = [v for v in results.values() if v["status"] == "present"]

    def unpack(label):
        check(label.startswith("v"), "cache_hit")
        return bytes.fromhex(label[1:]).decode()

    hits = Counter((unpack(v["early"]), unpack(v["late"])) for v in active)
    report = {
        "n": len(results),
        "states": sum(v["shared_states"] for v in active),
        "state_equalities": sum(v["shared_states"] * v["variables"] for v in active),
        "status": Counter(x["status"] for x in results.values()),
        "cache_hit": [{"before": a, "after": b, "n": n} for (a, b), n in sorted(hits.items())],
        "inputs": sha(d / "SHA256SUMS"),
        "logs": sha(d / "traces.tgz"),
    }
    (d / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print(report)
    (d / "results.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    {"controls": controls, "prepare": prepare, "finish": finish}[sys.argv[1]](
        *map(Path, sys.argv[2:])
    )
