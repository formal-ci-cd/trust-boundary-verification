"""Count source locations and translation invariants. No repository risk queries."""

import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter
from pathlib import Path

from probe import digest, load, require

V3 = Path(__file__).resolve().parents[1] / "v3"
sys.path.insert(0, str(V3))
import consistency
import induction
import levels
import objects
import receipt
from cohort_v3 import bound_file, lines, reconstruct, rejection

SAVE = {"upload-artifact", "cache", "cache/save"}
RESTORE = {"download-artifact", "cache", "cache/restore"}
COMMANDS = {
    "save": receipt.COMMAND.replace(b"!v3_wrong_order", b"!v3_not_inductive")
    .replace(b"!v3_received", b"!v3_created")
    .replace(b"-k 32", b"-k 16"),
    "object": receipt.COMMAND,
    "member": receipt.COMMAND,
}


def annotate(sites, m, name):
    if m is None:
        return [dict(x, status="rejected", diag=[]) for x in sites]
    jobs = m["ir"]["jobs"]
    result = []
    for s in sites:
        src = name + ":" + s["src"]
        action = s["action"]

        def here(obj, src=src):
            return obj["source"].removeprefix("./") == src

        pos = {
            (j, k): step["operations"]
            for j, x in enumerate(jobs)
            for k, step in enumerate(x["steps"])
            if here(step)
        }
        codes = sorted({d["code"] for d in m["ir"]["diagnostics"] if here(d)})
        saves = {
            (o["job"], o["step"])
            for o in m["objects"]
            if o["cache"] == (action != "upload-artifact")
        } & pos.keys()
        loads = {
            p
            for p, ops in pos.items()
            if any(
                op["kind"] == "Download"
                if action == "download-artifact"
                else op["kind"] == "Cache" and op["restore"]
                for op in ops
            )
        }

        def grade(keys, pos=pos):
            if not pos:
                return "unlinked"
            return "all" if keys == pos.keys() else "partial" if keys else "none"

        row = dict(s, diag=codes, n=len(pos), save=len(saves), restore=len(loads))
        if action in RESTORE:
            row["lookup"] = grade(loads)
        if action in SAVE:
            status = grade(saves)
        elif action in RESTORE:
            status = grade(loads)
        elif not pos:
            status = "unlinked"
        elif "action-contract" in codes:
            status = "version"
        elif "setup-cache-unresolved" in codes:
            status = "unbound"
        elif saves:
            status = "bound"
        elif any(c.startswith("setup-cache-") for c in codes):
            status = "other"
        else:
            status = "no-cache-op"
        result.append(dict(row, status=status))
    return result


def translate(binary, d, name, old, extra=(), solver=False):
    out = Path(tempfile.mkdtemp(dir=d)) / "model.smv"
    cmd = [binary, "compile", "./" + name, "--output", str(out), *extra]
    if old["mode"] != "standard":
        cmd.append("--no-job-limit")
    if solver and (old.get("size", 0) > 1048576 or old["mode"] in ["shared", "compact"]):
        cmd += ["--share-cache-save-guards", "--constrain-cache-priority"]
    elif old["mode"] in ["shared", "compact"]:
        cmd += [
            "--share-cache-save-guards",
            "--share-cache-guards" if old["mode"] == "shared" else "--compact-cache-priority",
        ]
    p = subprocess.run(cmd, check=False, cwd=d, capture_output=True, preexec_fn=bound_file)
    if p.returncode:
        require(
            p.returncode == 1
            and old["status"] == "rejected"
            and rejection(p.stderr.decode(errors="replace")) == old["reason"],
            p.stderr[:300],
        )
        return None, None
    return load(out.with_suffix(".smv.map.json")), out.read_text()


def scan(binary, d, name, old, sites):
    t = time.monotonic()
    m, raw = translate(binary, d, name, old)
    row = {"seconds": round(time.monotonic() - t, 4), "sites": annotate(sites, m, name)}
    if m is None:
        return dict(row, status="rejected", reason=old["reason"])
    return dict(
        row,
        status="converted",
        sha=hashlib.sha256(raw.encode()).hexdigest(),
        objects=len(m["objects"]),
        coverage=m["verdict"],
        jobs=len(m["ir"]["jobs"]),
        diagnostics=sorted({x["code"] for x in m["ir"]["diagnostics"]}),
    )


def produce(binary, d, name, old, dest, i):
    m, raw = translate(binary, d, name, old, solver=True)
    q, types = consistency.probes(m, raw)
    models = {"save": induction.augment(q)}
    info = {"types": types, "solver_input": hashlib.sha256(raw.encode()).hexdigest()}
    for kind in ("object", "member"):
        m, t = translate(binary, d, name, old, ["--trace-" + kind + "-receipts"], solver=True)
        projected = (objects if kind == "object" else levels).project(t)
        info[kind + "_projection"] = receipt.compare_base(projected, raw)
        n = len(m.get(kind + "_receipts", []))
        info[kind] = n
        if n:
            models[kind] = (objects.questions if kind == "object" else receipt.measure)(m, t)[0]
    for kind, model in models.items():
        f = dest / kind / (str(i) + ".smv")
        f.write_text(model)
        info[kind + "_sha"] = digest(f)
    return info


def package(dest, kind, rows):
    root = dest / kind
    files = sorted(root.glob("*.smv"), key=lambda p: (-p.stat().st_size, p.name))
    require(
        files
        and {int(f.stem): digest(f) for f in files}
        == {
            r["id"]: r["solver"][kind + "_sha"]
            for r in rows
            if kind + "_sha" in r.get("solver", {})
        },
        "file drift",
    )
    (root / "order").write_text("".join(f.stem + "\n" for f in files))
    (root / "commands").write_bytes(COMMANDS[kind])
    inputs = [root / "commands", root / "order", *files]
    manifest = root / "SHA256SUMS"
    manifest.write_text("".join(digest(f) + "  " + f.name + "\n" for f in inputs))
    with tarfile.open(root / "input.tar.gz", "x:gz") as t:
        for f in inputs + [manifest]:
            t.add(f, arcname=f.name)
    print(kind, len(files), digest(manifest), flush=True)


def main(base, new, source, dest):
    old = Path("outputs/provenance-v2")
    v3 = Path("outputs/provenance-v3")
    prev = lines(v3 / "accepted/rows.jsonl")
    sites = lines(source)
    require(len(sites) == len(prev) == 500, "cohort")
    dest.mkdir()
    for kind in COMMANDS:
        (dest / kind).mkdir()
    (dest / "pins.json").write_text(
        json.dumps(
            {
                "base": digest(base),
                "new": digest(new),
                "sites": digest(source),
                "previous": digest(v3 / "accepted/rows.jsonl"),
            }
        )
    )
    with (dest / "rows.jsonl").open("x") as db:
        for i, files, name, _ in reconstruct(old, v3):
            ref = prev[i]
            a = sites[i]
            require(
                ref["id"] == a["id"] == i
                and a["sha"] == digest(files[name])
                and not (a["aliases"] and a["sites"]),
                "selection",
            )
            with tempfile.TemporaryDirectory() as td:
                d = Path(td)
                for n, f in files.items():
                    (d / n).write_bytes(f.read_bytes())
                before = scan(base, d, name, ref, a["sites"])
                require(
                    ref["status"] == before["status"] and ref.get("sha") == before.get("sha"),
                    ("baseline", i),
                )
                after = scan(new, d, name, ref, a["sites"])
                row = {
                    "id": i,
                    "sha": a["sha"],
                    "counts": a["counts"],
                    "before": before,
                    "after": after,
                }
                if after.get("objects"):
                    row["solver"] = produce(new, d, name, ref, dest, i)
                    require(
                        sum(row["solver"]["types"].values()) == after["objects"], "object drift"
                    )
                print(json.dumps(row), file=db, flush=True)
                if i % 50 == 0:
                    print(i, flush=True)
    rows = lines(dest / "rows.jsonl")
    require(len(rows) == 500, "incomplete")
    for k in COMMANDS:
        package(dest, k, rows)
    for ver in ["before", "after"]:
        print(
            ver,
            Counter(x["status"] for row in rows for x in row[ver]["sites"] if x["action"] in SAVE),
        )


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
