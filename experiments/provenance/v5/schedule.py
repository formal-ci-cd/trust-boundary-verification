"""Existence only: conjoin a deterministic schedule without removing transitions."""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from check_models import digest, require

# isort: split
from cohort import (
    consistency,
    induction,
    lines,
    load,
    objects,
    receipt,
    reconstruct,
    translate,
)
from extend import chosen, logs, outcome, request


def restrict(src, order):
    pcs = {int(k) for k in re.findall(r"^  pc_j(\d+) : \{waiting,", src, re.MULTILINE)}
    require(order and len(order) == len(set(order)) and set(order) <= pcs, "jobs")
    clauses = "".join(
        f" !(pc_j{j} in {{done, failed, skipped, cancelled}}) : {j + 1};" for j in order
    )
    return (
        src
        + "\nTRANS cancel_job = 0\nTRANS operation_success\nTRANS actor = case"
        + clauses
        + " TRUE : 0; esac\n"
    )


def order_for(m, kind):
    jobs = m["ir"]["jobs"]
    lookup = {(x["run"], x["id"]): j for j, x in enumerate(jobs)}
    origins = {o["id"]: o for o in m["objects"]}
    targets = (
        [(o["id"], None) for o in m["objects"]]
        if kind == "save"
        else [(r["object"], r["job"]) for r in m[kind + "_receipts"]]
    )

    def path(j, order, active):
        if j in order:
            return
        require(j not in active, "needs cycle")
        for name in jobs[j]["needs"]:
            key = jobs[j]["run"], name
            if key in lookup:
                path(lookup[key], order, active | {j})
        order.append(j)

    choices = []
    seen = set()
    for obj, receiver in targets:
        o = origins[obj]
        owner = o["job"]
        if (owner, receiver) in seen:
            continue
        seen.add((owner, receiver))
        order = []
        path(owner, order, set())
        if receiver is not None:
            path(receiver, order, set())
        choices.append((sum(len(jobs[j]["steps"]) + 1 for j in order), order))
    return min(choices)[1]


def control(src, root):
    root.mkdir()
    for which in ("save", "member"):
        req = request(32) if which == "save" else request(64).replace(b"v3_created", b"v3_received")
        for tag, goal in [("normal", "present"), ("skip", "unconfirmed")]:
            model = src / ("save" if which == "save" else "") / tag / (which + ".smv")
            d = root / (which + "-" + tag)
            d.mkdir()
            f = d / "model.smv"
            order = order_for(load(model.parent / "plain.smv.map.json"), which)
            f.write_text(restrict(model.read_text(), order))
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=d,
                input=req,
                timeout=90,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            (d / "solver.log").write_bytes(p.stdout)
            actual = outcome(which, f, p.stdout, p.returncode)
            print(which, tag, actual)
            require(actual[0] == goal, "control")


def prepare(binary, current, dest):
    v = Path("outputs/provenance-v3")
    prev = lines(v / "accepted/rows.jsonl")
    require(digest(binary) == load(current / "pins.json")["new"], "compiler")
    targets = {kind: chosen(current, kind) for kind in ["save", "member"]}
    store = {}
    for group in targets:
        (dest / group).mkdir()
    for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v):
        selected = [
            (kind, idx)
            for kind, members in targets.items()
            for idx in (i, i + 1000)
            if idx in members
        ]
        if not selected:
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                (d / n).write_bytes(f.read_bytes())
            for group, idx in selected:
                kind = "save" if group == "save" else "object" if idx == i else "member"
                args = [] if kind == "save" else ["--trace-" + kind + "-receipts"]
                m, t = translate(binary, d, name, prev[i], args, solver=True)
                expected = targets[group][idx]
                original = (
                    induction.augment(consistency.probes(m, t)[0])
                    if kind == "save"
                    else (objects.questions if kind == "object" else receipt.measure)(m, t)[0]
                )
                require(original == expected.read_text(), "source drift")
                order = order_for(m, kind)
                f = dest / group / f"{idx}.smv"
                f.write_text(restrict(original, order))
                store[f"{group}-{idx}"] = {
                    "order": order,
                    "base": digest(expected),
                    "new": digest(f),
                }
    (dest / "links.json").write_text(json.dumps(store, indent=2))
    for group, files in targets.items():
        out = dest / group
        for name in ["order", "commands"]:
            (out / name).write_bytes((current / "retry" / group / name).read_bytes())
        inputs = [out / "order", out / "commands", *[out / f"{j}.smv" for j in sorted(files)]]
        (out / "SHA256SUMS").write_text("".join(digest(f) + "  " + f.name + "\n" for f in inputs))
        with tarfile.open(out / "input.tar.gz", "x:gz") as t:
            for f in inputs + [out / "SHA256SUMS"]:
                t.add(f, arcname=f.name)
        print(group, len(files), digest(out / "SHA256SUMS"))


def finish(current, dest):
    links = load(dest / "links.json")
    final = {}
    for group in ["save", "member"]:
        rows = {}
        cases = chosen(current, group)
        d = dest / group
        require(
            (d / "commands").read_bytes() == (current / "retry" / group / "commands").read_bytes(),
            "request",
        )
        data = logs(d / "traces.tgz", [{"id": i} for i in cases])
        for i, base in cases.items():
            link = links[f"{group}-{i}"]
            f = d / f"{i}.smv"
            require(
                digest(base) == link["base"]
                and digest(f) == link["new"]
                and f.read_text() == restrict(base.read_text(), link["order"]),
                "extension",
            )
            code, elapsed, h, label = data[f"{i}/status"].decode().split()
            raw = data[f"{i}/solver.log"]
            require(hashlib.sha256(raw).hexdigest() == h and label == "solver.log", "status")
            status, depth = outcome(group, f, raw, int(code))
            rows[i] = {
                "status": status,
                "depth": depth,
                "seconds": int(elapsed),
                "exit": int(code),
                "sha": h,
            }
        print(group, Counter((i >= 1000, r["status"], r["exit"]) for i, r in rows.items()))
        final[group] = rows
    (dest / "answers.json").write_text(json.dumps(final, indent=2))


if __name__ == "__main__":
    {"control": control, "prepare": prepare, "finish": finish}[sys.argv[1]](
        *(Path(x).resolve() for x in sys.argv[2:])
    )
