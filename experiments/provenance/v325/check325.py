"""Check the frozen inert controls. Keep all solver files outside the repository."""

import resource
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from panel325 import data, panel, registry, sha

P = Path(__file__).resolve().parent
sys.path.insert(0, str(P.parent / "v187"))
from evaluate import dump, need, parse, read, run

PIN = "c1f9d3d512ce3b40b6d4d15f4134a4ade466ba11e542b043418c196cd52d3478"
TOOLS = [
    "b7cce09378aec41cc35e7ef5ab55a7aeb226d4bb083abd4ee22589af673eda93",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
FIXED = ["1a2b03ceaa2b08926daaf0bb162b5e50f24eadebd1eb7fae8df06812d3496375", TOOLS[1]]


def one(d, b, k, files, spec, audit):
    work = d / k
    if not audit:
        work.mkdir()
        for n, v in files.items():
            (work / n).write_bytes(v)
    need(all((work / n).read_bytes() == v for n, v in files.items()), k)

    def call(args, stem):
        p = work / (stem + ".json")
        if not audit:
            dump(p, run(args, work, stem))
        r = read(p.read_bytes())
        need(r["cmd"] == args, k)
        return r["code"], (work / (stem + ".log")).read_bytes()

    status, log = call(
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
    if status:
        return {
            "status": "reject"
            if status == 1 and log.decode().startswith("エラー:")
            else "unknown",
            "reason": log.decode().split("\n")[0][:134],
            "code": status,
        }
    m = read((work / "model.smv.map.json").read_bytes())
    model = (work / "model.smv").read_bytes()
    objects = {}
    for o in m["objects"]:
        need(not o["cache"] and o["job"] >= 0 and o["step"] >= 0, k)
        label = o["name"] if spec.get("matrix") else str(o["step"]) + ":" + o["name"]
        need(label not in objects, k)
        objects[label] = o["id"]
    row = {
        "model": sha(model),
        "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
        "objects": sorted(objects),
    }
    if not objects:
        return {**row, "status": "no_objects"}
    props = {n: "AG !" + v for n, v in sorted(objects.items())}
    core, sep, tail = model.partition(b"CTLSPEC NAME ")
    need(sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), k)
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
    )
    q = work / "probe.smv"
    if not audit:
        q.write_bytes(probe)
    need(q.read_bytes() == probe, k)
    status, raw = call(["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"], "probe")
    row.update(probe=sha(probe), log=sha(raw))
    try:
        need(status == 0, k)
        ans, _ = parse(raw.decode(), {"properties": props})
    except (KeyError, ValueError):
        return {**row, "status": "unknown"}
    return {**row, "status": "ok", "reachable": sorted(k for k, v in ans.items() if v)}


def analyze(record):
    ref = registry()
    need(
        sha(data(ref)) == record["pin"] == PIN and ref.keys() == record["rows"].keys(),
        "input",
    )
    counts = defaultdict(Counter)
    groups = defaultdict(list)
    wrong = []
    for k, spec in ref.items():
        v = record["rows"][k]
        exp = spec["expected"]
        cat = k.split("-")[0]
        if v["status"] == "ok":
            need(set(v["reachable"]) <= set(v["objects"]) and v["objects"], k)
        if exp == "conditional":
            result = v["status"]
        elif v["status"] == "unknown":
            result = "unknown"
        elif exp == "reject":
            result = "rejected" if v["status"] == "reject" else "accepted"
        else:
            result = "agreement" if v.get("reachable") == exp else "mismatch"
        counts[cat][result] += 1
        if result in ("unknown", "accepted", "mismatch"):
            wrong.append(k)
        if "pair" in spec:
            groups[spec["pair"]].append(v)
    diffs = {}
    for group, rows in groups.items():
        fields = ["status", "reachable", "objects", "diagnostics", "model"]
        different = [
            f for f in fields if any(row.get(f) != rows[0].get(f) for row in rows)
        ]
        if different:
            diffs[group] = different
    print(dict(counts), "different groups", len(diffs), "exceptions", wrong[:22])
    return {"counts": dict(counts), "different": diffs, "exceptions": wrong}


def main(d, b, audit):
    need(sha(data(registry())) == PIN, "pin")
    if not audit:
        d.mkdir()
    tools = [b, Path(shutil.which("NuSMV"))]
    stamp = [sha(t.read_bytes()) for t in tools]
    need(stamp in (TOOLS, FIXED), "tools")
    with ThreadPoolExecutor(max_workers=6) as workers:
        tasks = {
            k: workers.submit(one, d, b, k, f, spec, audit) for k, f, spec in panel()
        }
        rows = {k: t.result() for k, t in tasks.items()}
    need([sha(t.read_bytes()) for t in tools] == stamp, "changed tools")
    x = {"pin": PIN, "tools": stamp, "rows": rows}
    x["results"] = analyze(x)
    p = d / "record.json"
    if not audit:
        dump(p, x)
    need(read(p.read_bytes()) == x, "archive")


def compare(before, after):
    for x, stamp in [(before, TOOLS), (after, FIXED)]:
        need(
            x["tools"] == stamp
            and analyze(x) == x["results"]
            and not x["results"]["different"],
            "archive",
        )
    ref = registry()
    failures = {
        k
        for k, v in ref.items()
        if k.startswith("shell-") and v["expected"] == "reject"
    }
    need(
        len(failures) == 13
        and failures == set(before["results"]["exceptions"])
        and not after["results"]["exceptions"],
        "scope",
    )
    untouched = 0
    for k, spec in ref.items():
        old = before["rows"][k]
        new = after["rows"][k]
        if k in failures:
            need(old["status"] == "ok" and old["reachable"] == ["blue"], k)
            need(new["status"] == "reject" and "matrix生成Shell" in new["reason"], k)
        else:
            need(old == new, k)
            untouched += 1
        if spec["expected"] == "conditional":
            need(new["status"] in ("no_objects", "ok"), k)
            if new["status"] == "no_objects":
                need("NoModeledSharedObject" in new["diagnostics"], k)
            else:
                need(
                    bool(
                        {"producer-path-assumption", "external-path-assumption"}
                        & set(new["diagnostics"])
                    ),
                    k,
                )
    print("new rejections", len(failures), "unchanged", untouched)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        compare(
            read((P / "record.json").read_bytes()),
            read((P / "after.json").read_bytes()),
        )
    else:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
