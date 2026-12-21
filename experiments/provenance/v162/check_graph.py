import itertools
import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from check import invoke
from design import digest, dump, material, need, plan

PIN = "5dd5cf0bc59131d23871ff5465e83bef9e57feb36607239bba10c2ea43acc3ea"


def audit_model(d):
    m = json.loads((d / "pair.smv.map.json").read_bytes())
    jobs = m["ir"]["jobs"]
    sources = {o["id"]: jobs[o["job"]]["id"] for o in m["objects"]}
    expr = {}
    for r in m["object_receipts"]:
        key = jobs[r["job"]]["id"] + "_" + sources[r["object"]]
        need(key not in expr, key)
        expr[key] = m["run_pair"]["object_restorations"][r["received"]]
    need(
        set(expr) == {site + "_" + x for site in ("report", "review") for x in "abc"},
        "binding",
    )
    both = " & ".join(
        "(" + " | ".join(expr[k] for k in expr if k.startswith(t)) + ")"
        for t in ["report", "review"]
    )
    double = " | ".join(
        "(" + expr[a] + " & " + expr[b] + ")"
        for a, b in itertools.combinations(expr, 2)
        if a[-1] != b[-1]
    )
    expr.update(
        p2="pr_object_restored",
        write="pr_object_restored_contents_write",
        both=both,
        double=double,
    )
    body = (d / "pair.smv").read_text()
    prefix, marker, tail = body.partition("CTLSPEC NAME")
    need(
        marker
        and all(
            line.startswith("CTLSPEC NAME")
            for line in (marker + tail).splitlines()
            if line.strip()
        ),
        "suffix",
    )
    audit = prefix + "\nTRANS cancel_job = 0\nDEFINE\n"
    audit += "".join("  q162_" + k + " := " + v + ";\n" for k, v in expr.items())
    audit += "CTLSPEC FALSE;\n" + "".join("CTLSPEC AG !q162_" + k + ";\n" for k in expr)
    return audit, expr


def run(binary, root, k, audit):
    d = root / k
    files = material(list(map(int, k)))
    if not audit:
        d.mkdir()
        for n, body in files.items():
            (d / n).write_bytes(body)
        rc, _ = invoke(
            [
                binary,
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
            ],
            d,
            "compile",
        )
        dump(d / "build.json", rc)
    need(all((d / n).read_bytes() == body for n, body in files.items()), k)
    if json.loads((d / "build.json").read_text()) != 0:
        return {"unknown": "compile"}
    probe, names = audit_model(d)
    if not audit:
        (d / "audit.smv").write_text(probe)
        rc, _ = invoke(["NuSMV", "-dynamic", "-ctt", "audit.smv"], d, "ctl")
        dump(d / "status.json", rc)
    need((d / "audit.smv").read_text() == probe, k)
    log = (d / "ctl.out").read_text()
    if (
        json.loads((d / "status.json").read_text()) != 0
        or "No deadlock state exists" not in log
        or not re.search(r"-- specification FALSE\s+is false", log)
        or re.search(r"\b(?:error|fatal|undefined|aborting)\b", log, re.IGNORECASE)
    ):
        return {"unknown": "solver"}
    result = {}
    for name in names:
        [ans] = re.findall(
            r"^-- specification AG !q162_" + name + r"\s+is (true|false)\s*$",
            log,
            re.MULTILINE,
        )
        result[name] = ans == "false"
    return {
        "result": result,
        "hashes": {n.name: digest(n.read_bytes()) for n in d.iterdir()},
    }


def predict(paths):
    a = {x + "_" + y: x + "_" + y in paths for x in ("report", "review") for y in "abc"}
    return dict(
        **a,
        both=False,
        double=False,
        p2=bool(paths),
        write=any(x.startswith("review") for x in paths),
    )


def main(binary, root, audit):
    p = root / "labels.json"
    labels = plan()
    need(digest(p.read_bytes()) == PIN and json.loads(p.read_text()) == labels, "plan")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                labels,
                pool.map(lambda k: run(binary.resolve(), root, k, audit), labels),
                strict=True,
            )
        )
    stats = Counter()
    different = []
    for k, row in rows.items():
        exp = predict(labels[k]["expected"])
        single = predict(labels[k]["fixed"])
        stats["p2_expected"] += exp["p2"]
        stats["write_expected"] += exp["write"]
        stats["fixed_p2_missed"] += exp["p2"] and not single["p2"]
        stats["fixed_write_missed"] += exp["write"] and not single["write"]
        stats["fixed_any_route_missed"] += single != exp
        if "unknown" in row:
            stats["unknown"] += 1
            continue
        answers = row["result"]
        stats["known"] += 1
        stats["write"] += answers["write"]
        stats["p2"] += answers["p2"]
        stats["two_separate"] += all(
            any(answers[t + "_" + x] for x in "abc") for t in ["review", "report"]
        )
        stats["joint"] += answers["both"]
        stats["multiple"] += answers["double"]
        if answers != exp:
            different.append(k)
    result = {
        "pin": PIN,
        "binary": digest(binary.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "counts": stats,
        "mismatches": different,
        "max_states": max(r["states"] for r in labels.values()),
    }
    for name, obj in [("rows", rows), ("results", result)]:
        path = root / (name + ".json")
        if not audit:
            dump(path, obj)
        need(obj == json.loads(path.read_text()), name)
    print(result)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
