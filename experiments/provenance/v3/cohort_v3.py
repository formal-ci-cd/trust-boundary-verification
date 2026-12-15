"""Compile all frozen inputs again. Reuse a structural witness only for an identical model."""

import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from retry_v2 import bound_file
from sample import digest
from structure import rejection
from structure_v2 import REQUEST, plans, witness


def load(f):
    return json.loads(f.read_text())


def lines(f):
    return list(map(json.loads, f.read_text().splitlines()))


def reconstruct(old, root):
    data = plans(old)
    sources = lines(old / "structure/rows.jsonl")
    if len(data) != 500 or [r["id"] for r in sources] != list(range(500)):
        raise ValueError("cohort changed")
    added = []
    for i, item in enumerate(data):
        files = {Path(name).name: old / "files" / (h + ".yml") for name, h in item["files"].items()}
        if len(files) != len(item["files"]) or any(digest(f) != f.stem for f in files.values()):
            raise ValueError("archive drift")
        for f in sorted((root / "calls" / str(i)).glob("*.y*ml")):
            if f.name in files:
                if digest(f) != digest(files[f.name]):
                    raise ValueError("primary input changed")
            else:
                files[f.name] = f
                added.append((i, digest(f)))
        yield i, files, Path(item["primary"]).name, sources[i]
    expected = [
        (r["id"], r["sha256"])
        for r in load(root / "calls/sources.json")
        if r["status"] == "received"
    ]
    if sorted(added) != sorted(expected) or len(added) != 13:
        raise ValueError("unverified sibling")


def check(solver, folder, log):
    try:
        run = subprocess.run(
            [solver, "-int"],
            input=REQUEST,
            cwd=folder,
            timeout=90,
            stderr=subprocess.STDOUT,
            stdout=subprocess.PIPE,
        )
    except subprocess.TimeoutExpired:
        return dict(witness="timeout")
    log.write_bytes(gzip.compress(run.stdout))
    return dict(
        witness=witness(run.stdout.decode(errors="replace")) if not run.returncode else "error",
        log=hashlib.sha256(run.stdout).hexdigest(),
        exit=run.returncode,
    )


def compile_one(binary, solver, files, name, index, prior, verified, log):
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for n, f in files.items():
            with (d / n).open("xb") as out:
                out.write(f.read_bytes())
        args = [binary, "compile", "./" + name, "--output", "model.smv"]
        mode = "standard"
        for turn in range(2):
            proc = subprocess.run(args, cwd=d, capture_output=True, preexec_fn=bound_file)
            if proc.returncode == 0:
                break
            if proc.returncode != 1:
                return dict(status="process-error", exit=proc.returncode)
            reason = rejection(proc.stderr.decode(errors="replace"))
            if reason != "resource-bound" or turn:
                return dict(status="rejected", reason=reason, mode=mode)
            args += ["--no-job-limit"]
            mode = "extended"
            if index == 238:
                args += ["--share-cache-save-guards", "--compact-cache-priority"]
                mode = "compact"
            elif prior.get("status") != "converted":
                args += ["--share-cache-save-guards", "--share-cache-guards"]
                mode = "shared"
        m = load(d / "model.smv.map.json")
        key = digest(d / "model.smv")
        r = dict(
            status="converted",
            sha=key,
            mode=mode,
            coverage=m["verdict"],
            objects=bool(m["objects"]),
            jobs=len(m["ir"]["jobs"]),
            diagnostics=sorted({diag["code"] for diag in m["ir"]["diagnostics"]}),
            size=(d / "model.smv").stat().st_size,
        )
        if key == prior.get("sha") and prior.get("witness") == "one-step":
            r.update(witness="one-step", evidence="equal-hash", log=prior["log_sha"])
        elif key == verified:
            r.update(witness="pending", evidence="xeon")
        elif r["size"] > 128 * 1024 * 1024:
            r.update(witness="deferred-size", evidence="limit")
        else:
            r.update(**check(solver, d, log), evidence="fresh")
        return r


def aggregate(rows):
    if [r["id"] for r in rows] != list(range(500)):
        raise ValueError("bad denominator")
    ok = [r for r in rows if r["status"] == "converted"]
    return dict(
        n=len(rows),
        coverage=dict(Counter(r["coverage"] for r in ok)),
        changed=sum(r["change"] == "changed" for r in rows),
        modes=dict(Counter(r["mode"] for r in ok)),
        diagnostic=dict(Counter(k for r in ok for k in r["diagnostics"])),
        status=dict(Counter(r["status"] for r in rows)),
        evidence=dict(Counter(r["evidence"] for r in ok)),
        witness=dict(Counter(r["witness"] for r in ok)),
        reasons=dict(Counter(r.get("reason", "other") for r in rows if r["status"] != "converted")),
        deltas=dict(Counter(r["change"] for r in rows)),
        objects=sum(r["objects"] for r in ok),
    )


def run(binary, old, root, dest):
    dest.mkdir()
    solver = Path(shutil.which("NuSMV"))
    if digest(solver) != load(old / "structure/summary.json")["solver"]:
        raise ValueError("different NuSMV")
    (late,) = lines(old / "save.jsonl")
    with (dest / "rows.jsonl").open("x") as f:
        for i, files, name, r in reconstruct(old, root):
            before = late if i == late["id"] else r["extended"]
            result = compile_one(
                binary, solver, files, name, i, before, late["sha"], dest / f"{i}.gz"
            )
            if before["status"] == "converted":
                change = (
                    "lost"
                    if result["status"] != "converted"
                    else ("same" if result["sha"] == before["sha"] else "changed")
                )
            else:
                change = "added" if result["status"] == "converted" else "unresolved"
            print(json.dumps(dict(id=i, change=change, **result)), file=f, flush=True)
    report = aggregate(lines(dest / "rows.jsonl"))
    report.update(
        compiler=digest(binary),
        solver=digest(solver),
        request_sha=hashlib.sha256(REQUEST).hexdigest(),
    )
    (dest / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["deltas"], report["witness"], report["reasons"])


if __name__ == "__main__":
    run(*[Path(x).resolve() for x in sys.argv[1:]])
