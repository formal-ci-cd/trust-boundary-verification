"""Existential witnesses only. A bounded run never certifies absence."""

import json
import shutil
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path

from cohort import digest, load, require

# isort: split
# cohort sets the search path for the archived v3 modules.
from activation import activation, request
from consistency_audit import logs
from inspect_results import read
from receipt_extension import read as deep


def outcome(kind, model, data, code):
    if kind == "save":
        return activation(data, code, 32), None
    return deep(data, code, model.read_text())


def pending(root, kind):
    keys = ["save"] if kind == "save" else ["object", "member"]
    chosen = {}
    for key in keys:
        base = read(root / "full", root / "xeon", key)
        extra = read(root / "delta", root / "xeon/delta", key)
        for i in (root / "final" / key / "order").read_text().splitlines():
            r = (extra if i in extra else base)[i]
            f = root / "final" / key / (i + ".smv")
            require(r["model"] == digest(f), "model")
            if r["existence"] == "unknown":
                if r["invariant"] != "proved":
                    require(
                        key == "object"
                        and i == "238"
                        and r["invariant"] == "unknown"
                        and load(root / "decomposition.json")["model"] == digest(f),
                        "missing proof",
                    )
                    # Whole model did not finish initialization. Keep the direct
                    # result unknown and do not build a 64-frame instance here.
                    continue
                chosen[int(i) + (1000 if key == "member" else 0)] = f
    return chosen


def prepare(root, kind):
    chosen = pending(root, kind)
    d = root / "extra" / kind
    d.mkdir(parents=True)
    req = request(32) if kind == "save" else request(64).replace(b"v3_created", b"v3_received")
    for tag, want in [("normal", "present"), ("skip", "unconfirmed")]:
        m = root / "check2" / ("save" if kind == "save" else "") / tag / (kind + ".smv")
        temp = d / tag
        temp.mkdir()
        shutil.copyfile(m, temp / "model.smv")
        p = subprocess.run(
            ["NuSMV", "-int"],
            check=False,
            input=req,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=temp,
            timeout=60,
        )
        (temp / "solver.log").write_bytes(p.stdout)
        require(outcome(kind, m, p.stdout, p.returncode)[0] == want, "control")
    (d / "commands").write_bytes(req)
    files = []
    for i, m in sorted(chosen.items(), key=lambda a: -a[1].stat().st_size):
        f = d / f"{i}.smv"
        shutil.copyfile(m, f)
        files.append(f)
    (d / "order").write_text("".join(f.stem + "\n" for f in files))
    entries = [d / "order", d / "commands", *files]
    (d / "SHA256SUMS").write_text("".join(digest(f) + "  " + f.name + "\n" for f in entries))
    with tarfile.open(d / "input.tar.gz", "x:gz") as t:
        for f in [*entries, d / "SHA256SUMS"]:
            t.add(f, arcname=f.name)
    print(kind, len(chosen), digest(d / "SHA256SUMS"))


def finish(root, kind):
    d = root / "extra" / kind
    files = pending(root, kind)
    require(set(map(int, (d / "order").read_text().split())) == set(files), "selection")
    require(
        (d / "commands").read_bytes()
        == (request(32) if kind == "save" else request(64).replace(b"v3_created", b"v3_received")),
        "request",
    )
    data = logs(d / "traces.tgz", [{"id": i} for i in files])
    out = {}
    for i, path in files.items():
        require(digest(path) == digest(d / f"{i}.smv"), "model drift")
        code, seconds, h, name = data[f"{i}/status"].decode().split()
        from hashlib import sha256

        require(name == "solver.log" and sha256(data[f"{i}/solver.log"]).hexdigest() == h, "log")
        status, depth = outcome(kind, path, data[f"{i}/solver.log"], int(code))
        out[i] = {
            "status": status,
            "depth": depth,
            "code": int(code),
            "seconds": int(seconds),
            "model": digest(path),
        }
    (d / "outcomes.json").write_text(json.dumps(out, indent=2))
    print(kind, Counter((i >= 1000, v["status"], v["code"]) for i, v in out.items()))


if __name__ == "__main__":
    (prepare if sys.argv[1] == "prepare" else finish)(Path(sys.argv[2]), sys.argv[3])
