"""Specialize only the actor tests made impossible by a conjunctive scheduler."""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from depth import logs, request, validate
from schedule import digest, load, require, restrict

# Each subject is a pre-existing occurrence. No new workflows are sampled.
CASES = {"save": [(238, [9])], "object": [(328, [0, 1]), (238, [25, 26])]}


def specialized(base, order):
    allowed = {j + 1 for j in order}

    def replace(m):
        return m[0] if int(m[1]) in allowed else "FALSE"

    src = re.sub(r"(?<=\()actor = ([1-9]\d*)(?= & pc_j\d+ = )", replace, base)
    return restrict(src, order)


def review(log, order, k, kind):
    import trace_replay

    states = list(trace_replay.steps(log, k)) if kind != "save" else None
    text = log.decode().split("LIVE")[-1]
    blocks = re.split(r"^ *-> State: \d+\.\d+ <- *$", text, flags=re.MULTILINE)[1:]
    require(len(blocks) == k + 1, "frames")
    run = {}
    for b in blocks[:-1]:
        run.update(re.findall(r"^ +(\w+) = (\S+) *$", b, re.MULTILINE))
        actor = next(
            (
                j + 1
                for j in order
                if run["pc_j" + str(j)] not in {"done", "failed", "cancelled", "skipped"}
            ),
            0,
        )
        require(
            run["actor"] == str(actor)
            and run["operation_success"] == "TRUE"
            and run["cancel_job"] == "0",
            "outside schedule",
        )
    if states:
        require(len(states) == k + 1, "state alignment")


def commands(kind, k):
    req = request(k)
    return req if kind == "save" else req.replace(b"v3_created", b"v3_received")


def control(root, d):
    d.mkdir()
    for kind in CASES:
        k = 12 if kind == "save" else 26
        for tag, want in [("normal", "present"), ("skip", "unconfirmed")]:
            label = "save" if kind == "save" else "member"
            f = (
                root
                / "clean-v4/controls"
                / ("save" if kind == "save" else "")
                / tag
                / (kind + ".smv")
            )
            from schedule import order_for

            order = order_for(
                load(
                    f.parent / ("plain.smv.map.json" if kind == "save" else "objects.smv.map.json")
                ),
                kind,
            )
            w = d / (kind + tag)
            w.mkdir()
            model = w / "model.smv"
            model.write_text(specialized(f.read_text(), order))
            proc = subprocess.run(
                ["NuSMV", "-int"],
                input=commands(kind, k),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=90,
                cwd=w,
                check=False,
            )
            (w / "solver.log").write_bytes(proc.stdout)
            status, _ = validate(proc.stdout, proc.returncode, k, label, model)
            require(status == want, "control")
            if status == "present":
                review(proc.stdout, order, k, kind)
            print(kind, tag, status)
    # Exercise the transformation itself, even for fixtures with just one job.
    # Removing all actors except the first may prevent a receive. It must not
    # create one. Compare against the same schedule without substitution.
    for label, transform in [("plain", restrict), ("special", specialized)]:
        path = d / label
        path.mkdir()
        f = path / "model.smv"
        base = (root / "clean-v4/controls/normal/object.smv").read_text()
        f.write_text(transform(base, [0]))
        p = subprocess.run(
            ["NuSMV", "-int"],
            input=commands("object", 26),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
            cwd=path,
            check=False,
        )
        (path / "solver.log").write_bytes(p.stdout)
        require(
            validate(p.stdout, p.returncode, 26, "object", f)[0] == "unconfirmed", "inactive actor"
        )
    require(digest(d / "plain/model.smv") != digest(d / "special/model.smv"), "no substitution")


def run(root, mode, d):
    if mode == "control":
        return control(root, d)
    results = {}
    for kind, tasks in CASES.items():
        k = 12 if kind == "save" else 26
        folder = d / kind
        if mode == "prepare":
            folder.mkdir()
            (folder / "commands").write_bytes(commands(kind, k))
            (folder / "order").write_text("".join(f"{i}\n" for i, _ in tasks))
        else:
            raw = logs(folder / "traces.tgz", [{"id": i} for i, _ in tasks])
        inputs = [folder / "commands", folder / "order"]
        require(
            inputs[0].read_bytes() == commands(kind, k)
            and inputs[1].read_text().split() == [str(i) for i, _ in tasks],
            "requests",
        )
        for i, order in tasks:
            f = root / "c5" / kind / f"{i}.smv"
            row = load(root / "c5/initial.json")[kind][str(i)]
            require(row["model"] == digest(f) and row["existence"] == "unknown", "base")
            model = folder / f"{i}.smv"
            result = specialized(f.read_text(), order)
            if mode == "prepare":
                model.write_text(result)
            else:
                require(model.read_text() == result, "specialization")
                code, sec, h, label = raw[f"{i}/status"].decode().split()
                log = raw[f"{i}/solver.log"]
                require(label == "solver.log" and hashlib.sha256(log).hexdigest() == h, "log drift")
                status, first = validate(log, int(code), k, kind, model)
                if status == "present":
                    review(log, order, k, kind)
                results[f"{kind}-{i}"] = {
                    "model": digest(f),
                    "reduced": digest(model),
                    "status": status,
                    "first": first,
                    "exit": int(code),
                    "seconds": int(sec),
                    "sha": h,
                }
                print(kind, i, status, first, code, sec)
            inputs.append(model)
        manifest = "".join(digest(f) + "  " + f.name + "\n" for f in inputs)
        f = folder / "SHA256SUMS"
        if mode == "prepare":
            f.write_text(manifest)
            with tarfile.open(folder / "input.tar.gz", "x:gz") as archive:
                for p in [*inputs, f]:
                    archive.add(p, arcname=p.name)
            print(kind, len(tasks), digest(f))
        else:
            require(f.read_text() == manifest, "manifest")
    if mode == "finish":
        (d / "answers.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
