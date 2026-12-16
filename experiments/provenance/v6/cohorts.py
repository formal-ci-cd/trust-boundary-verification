"""Two 500-input sets with a single identical driver. Measure structure only."""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from long_order import check, pack, read, sha
from routes import classify, test

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from cohort import (
    COMMANDS,
    annotate,
    bound_file,
    consistency,
    induction,
    objects,
    receipt,
    rejection,
)
from summary import score

SETS = {
    "dev": (
        "outputs/provenance-study-v1/selection.json",
        "outputs/provenance-v2/files",
        "ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f",
    ),
    "confirm": (
        "holdout/selection.json",
        "holdout/files",
        "bc3fca911042c041f3ba9a4512d1a415169ab0c5a3c1620478253f327345a684",
    ),
}
FLAGS = ["--no-job-limit", "--share-cache-save-guards", "--constrain-cache-priority"]
LOAD = b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n"
REQUEST = {"load": LOAD, "save": COMMANDS["save"], "object": COMMANDS["object"]}


def convert(binary, folder, names, extra=False):
    dest = "observed.smv" if extra else "model.smv"
    cmd = [binary, "compile", *names, *FLAGS, "--output", dest]
    if extra:
        cmd.append("--trace-object-receipts")
    start = time.monotonic()
    p = subprocess.run(cmd, cwd=folder, preexec_fn=bound_file, capture_output=True, check=False)
    ms = round((time.monotonic() - start) * 1000, 2)
    if p.returncode:
        return {
            "status": "rejected",
            "reason": rejection(p.stderr.decode(errors="replace"))
            if p.returncode == 1
            else "runtime-error",
            "code": p.returncode,
            "ms": ms,
        }, None
    path = folder / dest
    m = read(folder / (dest + ".map.json"))
    check(path.stat().st_size > 0, "empty")
    return {
        "status": "converted",
        "ms": ms,
        "coverage": m["verdict"],
        "sha": sha(path),
        "size": path.stat().st_size,
        "jobs": len(m["ir"]["jobs"]),
        "objects": len(m["objects"]),
    }, m


def measure(binary, wd, names, sites, out, i):
    base, m = convert(binary, wd, names)
    base["sites"] = annotate(sites, m, "input.yml")
    result = {"scan": base, "solver": {}}
    if m is None:
        return result
    orig = wd / "model.smv"
    shutil.copyfile(orig, out / "load" / f"{i}.smv")
    result["solver"]["load"] = base["sha"]
    if not m["objects"]:
        result["graph"] = classify(m)
        return result
    raw = orig.read_text()
    questions, _ = consistency.probes(m, raw)
    f = out / "save" / f"{i}.smv"
    f.write_text(induction.augment(questions))
    result["solver"]["save"] = sha(f)
    run, obs = convert(binary, wd, names, True)
    result["observed"] = run
    if obs is None:
        return result
    text = (wd / "observed.smv").read_text()
    result["projection"] = receipt.compare_base(objects.project(text), raw)
    result["graph"] = classify(obs)
    if result["graph"]["entries"]:
        obj = out / "object" / f"{i}.smv"
        obj.write_text(objects.questions(obs, text)[0])
        result["solver"]["object"] = sha(obj)
    return result


def sample(binary, root, tag, target):
    index, folder, pin = SETS[tag]
    if tag == "confirm":
        index, folder = root / index, root / folder
    folder = Path(folder)
    index = Path(index)
    check(sha(index) == pin, "rank list")
    d = target / tag
    d.mkdir()
    for kind in REQUEST:
        (d / kind).mkdir()
    sites = d / "sites.jsonl"
    with sites.open("x") as f:
        subprocess.run(
            ["ruby", Path(__file__).with_name("sites.rb"), index, folder, pin], stdout=f, check=True
        )
    rows = [json.loads(l) for l in sites.read_text().splitlines()]
    check(len(rows) == 500, "length")
    inputs = read(index)["sample"]
    allrows = []
    with (d / "reports.jsonl").open("x") as out:
        for i, (item, row) in enumerate(zip(inputs, rows, strict=True)):
            source = folder / (item["sha256"] + ".yml")
            check(row["id"] == i and row["sha"] == sha(source) == item["sha256"], "input")
            with tempfile.TemporaryDirectory() as td:
                wd = Path(td)
                shutil.copyfile(source, wd / "input.yml")
                r = measure(binary, wd, ["./input.yml"], row["sites"], d, i)
            r.update(id=i, input=row["sha"], alias=row.get("aliases"), parse=row.get("error"))
            allrows.append(r)
            print(json.dumps(r), file=out, flush=True)
    report = score(allrows, "scan")
    report.update(
        graph=Counter(x["graph"]["category"] if "graph" in x else "unavailable" for x in allrows),
        aliases=sum(bool(x["alias"]) for x in allrows),
        parser_failures=sum(bool(x["parse"]) for x in allrows),
        projection=Counter(x.get("projection", "unmeasured") for x in allrows),
    )
    (d / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    (d / "inputs.json").write_text(
        json.dumps(
            {
                "compiler": sha(binary),
                "rows": sha(d / "reports.jsonl"),
                "sites": sha(sites),
                "source": pin,
            }
        )
    )
    print(
        tag,
        report["graph"],
        report["inputs"],
        report["save"]["status"],
        report["restore"]["status"],
        flush=True,
    )
    for kind, req in REQUEST.items():
        place = d / kind
        ids = sorted(
            (r["id"] for r in allrows if kind in r["solver"]),
            key=lambda x: -(place / f"{x}.smv").stat().st_size,
        )
        check(len(ids) > 0 and len(set(ids)) == len(ids), "empty")
        (place / "order").write_text("".join(str(i) + "\n" for i in ids))
        (place / "commands").write_bytes(req)
        pack(place, [place / "commands", place / "order", *[place / f"{i}.smv" for i in ids]])


def controls(binary, root):
    test()
    root.mkdir()
    for kind in REQUEST:
        (root / kind).mkdir()
    old = Path("outputs/provenance-v5/clean-v4/controls/normal")
    for i, chain in enumerate(["normal", "cache"]):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            if i == 0:
                names = ["0.yml", "1.yml"]
                for name in names:
                    shutil.copyfile(old / name, d / name)
            else:
                names = ["input.yml"]
                path = Path("outputs/provenance-v5/full5/single/split-v4-normal.yml")
                shutil.copyfile(path, d / names[0])
            row = measure(binary, d, names, [], root, i)
            print(chain, row.get("graph"))
            graph = row["graph"]
            check(
                (
                    i == 0
                    and "A.cross-run" in graph["labels"]
                    and "A.needs" in graph["labels"]
                    and "AA" in graph["relay_candidates"]
                )
                or (i == 1 and "C.needs" in graph["labels"]),
                "fixture",
            )
            for k, req in REQUEST.items():
                w = root / f"{k}-{i}"
                w.mkdir()
                shutil.copyfile(root / k / f"{i}.smv", w / "model.smv")
                p = subprocess.run(
                    ["NuSMV", "-int"],
                    cwd=w,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    input=req,
                    timeout=60,
                    check=False,
                )
                (w / "solver.log").write_bytes(p.stdout)
                text = p.stdout.decode()
                check(p.returncode == 0 and "ERROR" not in text, "test")
                if k == "load":
                    check("Number of bits:" in text and "FINISHED" in text, "load")
                else:
                    from controls import decode

                    check(
                        decode(k, p.stdout, 0) == {"invariant": "proved", "existence": "present"},
                        "solver",
                    )


if __name__ == "__main__":
    b, d, target = map(Path, sys.argv[1:4])
    b = b.resolve()
    if sys.argv[4] == "control":
        controls(b, target)
    else:
        target.mkdir()
        for tag in SETS:
            sample(b, d, tag, target)
