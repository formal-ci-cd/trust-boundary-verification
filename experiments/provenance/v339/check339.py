"""Check site coverage and same-object receipt in isolated push-only controls."""

import resource
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fixtures339 import cases, data, digest, registry

P = Path(__file__).resolve().parent
sys.path.insert(0, str(P.parent / "v187"))
from evaluate import dump, need, parse, read, run

PIN = "e83e92bda663d53aaa0192a07de9837c600cbaeace72a23c695c2a2ca3a26d8e"
TOOLS = [
    "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]


def structure(m, sites):
    need(m.get("run_pair") is None and len(m["ir"]["workflows"]) == 1, "one run")
    instances = [
        (j, job)
        for j, job in enumerate(m["ir"]["jobs"])
        if job["original_id"] == "example"
    ]
    need(instances, "job")
    objects = {x["id"]: x for x in m["objects"]}
    need(
        len(objects) == len(m["objects"])
        and not any(x["cache"] for x in objects.values()),
        "objects",
    )
    locations = {}
    bits = ""
    summary = {}
    for key in ("primary", "second", "receive"):
        if key not in sites:
            continue
        n = Counter()
        for j, job in instances:
            steps = [
                (s, t)
                for s, t in enumerate(job["steps"])
                if t["source"].endswith(":jobs.example." + sites[key])
            ]
            need(len(steps) <= 1, key)
            if not steps:
                continue
            n["step"] += 1
            s, t = steps[0]
            target = "Download" if key == "receive" else "Upload"
            if not any(o["kind"] == target for o in t["operations"]):
                continue
            n["operation"] += 1
            if key != "receive" and not any(
                (o["job"], o["step"]) == (j, s) for o in objects.values()
            ):
                continue
            need((j, s) not in locations, key)
            locations[j, s] = key
            n["mapped"] += 1
        summary[key] = [n[w] for w in ("step", "operation", "mapped")]
        bits += str(int(n["mapped"] == len(instances)))
    need(
        all(
            locations.get((o["job"], o["step"])) in ("primary", "second")
            for o in objects.values()
        ),
        "save position",
    )
    return (
        {
            "positions": bits,
            "instances": len(instances),
            "details": summary,
            "candidates": sorted(o["name"] for o in objects.values()),
        },
        locations,
        objects,
    )


def questions(m, locations, objects):
    success = "v" + b"success".hex()
    predicates = {
        "download_succeeded": " | ".join(
            f"(outcome_j{j}_s{s} = {success})"
            for (j, s), tag in locations.items()
            if tag == "receive"
        )
    }
    need(predicates["download_succeeded"], "receipt site")
    latches = {}
    for r in m.get("object_receipts", []):
        k = r["job"], r["step"], r["object"]
        need(
            locations.get(k[:2]) == "receive" and k[2] in objects and k not in latches,
            "receipt binding",
        )
        latches[k] = r["received"]
    members = defaultdict(list)
    for f in m.get("member_receipts", []):
        k = f["job"], f["step"], f["object"]
        if f["destination"] == "/workspace/inbox/note.txt":
            need(k in latches, "member binding")
            members[f["object"]].append(f"({latches[k]} & {f['received']})")
    for name in sorted(objects):
        predicates["saved_" + name] = name
        if members[name]:
            predicates["delivered_" + name] = " | ".join(members[name])
    return predicates


def one(d, k, files, spec, b, audit):
    work = d / k
    if not audit:
        work.mkdir()
        for name, value in files.items():
            (work / name).write_bytes(value)
    need(all((work / name).read_bytes() == value for name, value in files.items()), k)

    def call(args, tag):
        path = work / (tag + ".json")
        if not audit:
            dump(path, run(args, work, tag))
        status = read(path.read_bytes())
        need(status["cmd"] == args, k)
        return status["code"], (work / (tag + ".log")).read_bytes()

    code, log = call(
        [
            str(b),
            "compile",
            "source.yml",
            "--scenario",
            "settings.json",
            "--output",
            "model.smv",
            *spec["args"],
        ],
        "build",
    )
    if code:
        rejected = (
            code == 1
            and log.decode().startswith("エラー:")
            and "matrix生成Shell" in log.decode()
        )
        return {
            "positions": "reject" if rejected else "unknown",
            "build_log": digest(log),
        }
    m = read((work / "model.smv.map.json").read_bytes())
    model = (work / "model.smv").read_bytes()
    row, locations, objects = structure(m, spec["sites"])
    row["diagnostics"] = sorted({c["code"] for c in m["ir"]["diagnostics"]})
    row["model"] = digest(model)
    core, sep, tail = model.partition(b"CTLSPEC NAME ")
    need(
        sep
        and all(t.startswith(sep) for t in (sep + tail).splitlines())
        and b"trial339_" not in core,
        k,
    )
    scored = spec["expected"]["positions"] == row["positions"] and set(
        row["positions"]
    ) == {"1"}
    predicates = questions(m, locations, objects) if scored else {}
    props = {key: f"AG !trial339_{i}" for i, key in enumerate(predicates)}
    definitions = (
        (
            "DEFINE\n"
            + "".join(
                f"  trial339_{i} := {value};\n"
                for i, value in enumerate(predicates.values())
            )
        )
        if predicates
        else ""
    )
    probe = (
        core
        + (
            "\n"
            + definitions
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {v};\n" for v in props.values())
        ).encode()
    )
    q = work / "probe.smv"
    if not audit:
        q.write_bytes(probe)
    need(q.read_bytes() == probe, k)
    code, log = call(["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"], "probe")
    row.update(log=digest(log), query=digest(probe), questions=len(props))
    try:
        need(code == 0, k)
        answers, _ = parse(log.decode(), {"properties": props})
    except (ValueError, KeyError):
        row["initial_and_total"] = False
        return row
    row["initial_and_total"] = True
    if scored:
        row["download_succeeded"] = answers["download_succeeded"]
        for what in ("saved", "delivered"):
            keys = [key for key in objects if what + "_" + key in answers]
            row[what] = (
                sorted(
                    objects[key]["name"] for key in keys if answers[what + "_" + key]
                )
                if keys
                else None
            )
    return row


def recount(record):
    ref = registry()
    need(
        digest(data(ref)) == PIN == record["pin"]
        and record["tools"] == TOOLS
        and ref.keys() == record["rows"].keys(),
        "version",
    )
    marks = Counter()
    mismatch = {}
    for key, v in record["rows"].items():
        expected = ref[key]["expected"]
        if v["positions"] == "reject":
            marks["rejected"] += 1
        elif not v.get("initial_and_total"):
            marks["unknown"] += 1
        else:
            marks["mapped_sites"] += v["positions"].count("1")
            marks["complete" if set(v["positions"]) == {"1"} else "partial"] += 1
            marks["questions"] += v["questions"]
        diff = {k: [x, v.get(k)] for k, x in expected.items() if x != v.get(k)}
        if diff:
            mismatch[key] = diff
    return {"counts": dict(marks), "mismatch": mismatch}


def validate(record):
    summary = recount(record)
    print(summary["counts"], "differences", summary["mismatch"])
    need(summary == record["summary"] and not summary["mismatch"], "expectations")
    need(not summary["counts"].get("unknown"), "unknown")
    ref = registry()
    logical = Counter()
    for k, v in record["rows"].items():
        if v["positions"] == "reject":
            need("build_log" in v and "model" not in v, k)
            continue
        sites = ref[k]["sites"]
        need(sites.keys() == v["details"].keys(), k)
        for key, bit in zip(sites, v["positions"], strict=True):
            step, op, mapped = v["details"][key]
            need(
                0 <= mapped <= op <= step <= v["instances"]
                and bool(int(bit)) == (mapped == v["instances"]),
                k,
            )
        claimed = {"saved", "delivered", "download_succeeded"}
        if "0" in v["positions"]:
            need(claimed.isdisjoint(v) and v["questions"] == 0, k)
            continue
        need(claimed <= v.keys() and type(v["download_succeeded"]) is bool, k)
        need(set(v["saved"]) <= set(v["candidates"]), k)
        # Every formal delivery in this panel concerns the single requested name.
        target = v["delivered"] is not None
        need(v["questions"] == 1 + len(v["candidates"]) + int(target), k)
        if target:
            need(set(v["delivered"]) <= set(v["saved"]), k)
        logical["success"] += int(v["download_succeeded"])
        logical["receipt"] += int(bool(v["delivered"]))
        logical["no_receipt"] += int(v["delivered"] == [])
        logical["no_atom"] += int(not target)
    need(len({r["files"]["source.yml"] for r in ref.values()}) == 15, "roots")
    row = record["rows"]
    need(
        row["base"]["model"] == row["wrap-static"]["model"]
        and row["wrap-missing"]["diagnostics"] == row["contract"]["diagnostics"]
        and row["wrap-missing"]["details"]["primary"] == [0, 0, 0]
        and row["contract"]["details"]["primary"] == [1, 0, 0],
        "identical diagnostics, different layers",
    )
    need(
        row["grid-report"]["candidates"]
        == row["grid-other"]["candidates"]
        == ["other", "report"]
        and row["grid-report"]["instances"] == row["grid-other"]["instances"] == 2,
        "same choices",
    )
    print(dict(logical))


def main(d, b, audit):
    need(digest(data(registry())) == PIN, "registry")
    if not audit:
        d.mkdir()
    tools = [b, Path(shutil.which("NuSMV"))]
    need([digest(t.read_bytes()) for t in tools] == TOOLS, "tools")
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {k: pool.submit(one, d, k, f, s, b, audit) for k, f, s in cases()}
        rows = {k: t.result() for k, t in jobs.items()}
    need([digest(t.read_bytes()) for t in tools] == TOOLS, "tools")
    obj = {"pin": PIN, "tools": TOOLS, "rows": rows}
    obj["summary"] = recount(obj)
    p = d / "record.json"
    if not audit:
        dump(p, obj)
    need(read(p.read_bytes()) == obj, "record")
    validate(obj)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        obj = read((P / "record.json").read_bytes())
        validate(obj)
    else:
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
