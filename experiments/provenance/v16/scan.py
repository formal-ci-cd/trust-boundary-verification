"""Paired offline structural census. No job is executed; no vulnerability labels."""

import argparse
import hashlib
import json
import resource
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SAMPLES = {
    "dev": (
        "provenance-study-v1/selection.json",
        "provenance-v2/files",
        "ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f",
    ),
    "confirm": (
        "provenance-v6/holdout/selection.json",
        "provenance-v6/holdout/files",
        "bc3fca911042c041f3ba9a4512d1a415169ab0c5a3c1620478253f327345a684",
    ),
}
FLAGS = [
    "--no-job-limit",
    "--share-cache-save-guards",
    "--constrain-cache-priority",
    "--trace-object-receipts",
    "--trace-member-receipts",
]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(test, msg):
    if not test:
        raise ValueError(msg)


def write(p, data):
    with p.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def inputs(root):
    for group, (rank, folder, pin) in SAMPLES.items():
        p = root / rank
        require(digest(p) == pin, "selection digest")
        rows = json.loads(p.read_text())["sample"]
        require(len(rows) == 500, "sample size")
        for i, item in enumerate(rows):
            h = item["sha256"]
            source = root / folder / (h + ".yml")
            require(digest(source) == h, "input digest")
            yield f"{group}-{i:03d}", source


def shape(o):
    if o.get("merge"):
        return "merge"
    pats = [p for p in o["patterns"] if not p.startswith("!")]
    if not pats:
        return "unknown"
    if len(pats) > 1:
        return "multiple"
    if any(c in pats[0] for c in "*?["):
        return "pattern"
    if pats[0].endswith("/"):
        return "directory"
    return "literal"


def classify(m):
    sources = {r["object"] for r in m.get("object_receipts", [])}
    objects = [o for o in m["objects"] if o["id"] in sources]
    require(len(sources) == len(objects), "object identity")
    members = [r for r in m["members"] if r["object"] in sources]
    named = m.get("member_receipts", [])
    require(all(r["object"] in sources for r in named), "member outside object")
    media = "".join(sorted({"C" if o["cache"] else "A" for o in objects}))
    layouts = sorted({shape(o) for o in objects if not o["cache"]})
    return {
        "media": media,
        "layouts": layouts,
        "objects": len(m["objects"]),
        "named": len(named),
        "material": "named" if named else "region" if members else "none",
        "upload_count": len(m.get("upload_presence", [])),
    }


def run(binary, args, spec):
    key, source = spec
    d = args.destination / key
    d.mkdir()
    shutil.copyfile(source, d / "input.yml")
    result = {"key": key, "source": source.stem}
    cmd = [binary, "compile", "./input.yml", *FLAGS, "--output", "model.smv"]
    if args.mode != "original":
        cmd.append("--" + args.mode)
    with (d / "compile.log").open("xb") as log:
        proc = subprocess.run(
            cmd, cwd=d, check=False, stdout=log, stderr=subprocess.STDOUT
        )
    result["exit"] = proc.returncode
    if proc.returncode:
        require(proc.returncode == 1, f"{key}: abnormal exit {proc.returncode}")
        return result
    p = d / "model.smv"
    manifest = d / "model.smv.map.json"
    m = json.loads(manifest.read_text())
    result.update(model=digest(p), mapping=digest(manifest), **classify(m))
    if args.flatten:
        request = b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n"
        r = subprocess.run(
            ["NuSMV", "-int"],
            check=False,
            input=request,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=d,
            timeout=120,
        )
        (d / "load.log").write_bytes(r.stdout)
        result["load_exit"] = r.returncode
        result["flat"] = (
            not r.returncode
            and b"NuSMV > FINISHED" in r.stdout
            and b"Number of bits:" in r.stdout
            and not any(
                t in r.stdout.upper() for t in [b"ERROR", b"UNDEFINED", b"ABORTING"]
            )
        )
    return result


def summarize(rows):
    ok = [r for r in rows if r["exit"] == 0]
    cand = [r for r in ok if r["media"]]
    absent = [r for r in cand if not r["named"]]
    return {
        "n": len(rows),
        "compiled": len(ok),
        "flat": sum(r.get("flat", False) for r in ok),
        "save": sum(bool(r["objects"]) for r in ok),
        "receive": len(cand),
        "named": len(cand) - len(absent),
        "missing": Counter(r["media"] for r in absent),
        "material": Counter(r["material"] for r in absent),
        "missing_layout": Counter(
            "+".join(r["layouts"]) or "no-artifact" for r in absent
        ),
        "upload_models": sum(bool(r["upload_count"]) for r in ok),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument(
        "mode",
        choices=[
            "original",
            "assume-upload-present",
            "trace-upload-presence",
            "assume-upload-input",
        ],
    )
    p.add_argument("--flatten", action="store_true")
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    binary = args.binary.resolve()
    args.destination.mkdir()
    records = list(inputs(Path("outputs")))
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda x: run(binary, args, x), records))
    write(args.destination / "records.json", rows)
    report = {
        name: summarize([r for r in rows if r["key"].startswith(name)])
        for name in SAMPLES
    }
    report.update(
        total=summarize(rows),
        binary=digest(binary),
        mode=args.mode,
        stack=resource.getrlimit(resource.RLIMIT_STACK)[0],
    )
    write(args.destination / "summary.json", report)
    print(report["total"])


if __name__ == "__main__":
    main()
