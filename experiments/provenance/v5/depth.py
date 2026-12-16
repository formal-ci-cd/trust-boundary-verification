"""A secondary length stratum. The path-length estimate is not a lower bound."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path

from check_models import digest, inspect, require

# isort: split
from activation import activation, request
from cohort import load
from consistency_audit import logs


def validate(log, rc, depth, group, smv):
    if group == "save":
        return activation(log, rc, depth), None
    text = log.decode(errors="replace").replace("NuSMV > ", "")
    if rc or re.search(
        r"error|undefined|aborting|not well typed|cannot assign|unknown command",
        text,
        re.IGNORECASE,
    ):
        return "unknown", None
    if re.findall(r"^(LIVE|COMPLETE) *$", text, re.MULTILINE) != ["LIVE", "COMPLETE"]:
        return "unknown", None
    if (
        f"-- no counterexample found with bound {depth} and no loop" in text
        and "-- specification" not in text
    ):
        return "unconfirmed", None
    first, _ = inspect(smv.read_text(), log, depth)
    return "present", first


def run(root, mode):
    guide = root / "schedule2"
    previous = load(guide / "answers.json")
    info = load(guide / "links.json")
    for group, base, bound in [("save", 32, 64), ("member", 64, 160)]:
        other = load(root / "c4/retry" / group / "answers.json")
        d = root / "long" / group
        todo = {}
        req = request(bound)
        if group == "member":
            req = req.replace(b"v3_created", b"v3_received")
        for key, item in previous[group].items():
            if "present" in (item["status"], other[key]["status"]):
                continue
            f = guide / group / (key + ".smv")
            link = info[group + "-" + key]
            require(digest(f) == link["new"], "drift")
            domains = re.findall(r"^  pc_j(\d+) : \{([^}]+)\};", f.read_text(), re.MULTILINE)
            lens = {
                int(n): sum(
                    v.strip() not in {"done", "failed", "skipped", "cancelled"}
                    for v in labels.split(",")
                )
                for n, labels in domains
            }
            estimate = sum(lens[j] for j in link["order"])
            if base < estimate <= bound:
                todo[int(key)] = {"length": estimate, "model": digest(f)}
        if mode == "prepare":
            d.mkdir(parents=True)
            for tag, want in [("normal", "present"), ("skip", "unconfirmed")]:
                wd = d / tag
                wd.mkdir()
                model = wd / "model.smv"
                shutil.copyfile(guide / (group + "-" + tag) / "model.smv", model)
                p = subprocess.run(
                    ["NuSMV", "-int"],
                    cwd=wd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    input=req,
                    timeout=90,
                    check=False,
                )
                (wd / "solver.log").write_bytes(p.stdout)
                require(validate(p.stdout, p.returncode, bound, group, model)[0] == want, "control")
            (d / "commands").write_bytes(req)
            (d / "order").write_text("".join(str(k) + "\n" for k in sorted(todo)))
            inputs = [d / "commands", d / "order"]
            for n in sorted(todo):
                path = d / f"{n}.smv"
                shutil.copyfile(guide / group / path.name, path)
                inputs.append(path)
            (d / "SHA256SUMS").write_text("".join(digest(f) + "  " + f.name + "\n" for f in inputs))
            with tarfile.open(d / "input.tar.gz", "x:gz") as t:
                for f in [*inputs, d / "SHA256SUMS"]:
                    t.add(f, arcname=f.name)
            print(group, len(todo), digest(d / "SHA256SUMS"))
        else:
            require(
                (d / "commands").read_bytes() == req
                and sorted(map(int, (d / "order").read_text().split())) == sorted(todo),
                "request",
            )
            raw = logs(d / "traces.tgz", [{"id": k} for k in todo])
            for k, r in todo.items():
                f = d / f"{k}.smv"
                require(digest(f) == r["model"], "modified model")
                code, sec, h, label = raw[f"{k}/status"].decode().split()
                log = raw[f"{k}/solver.log"]
                require(label == "solver.log" and h == hashlib.sha256(log).hexdigest(), "log drift")
                status, first = validate(log, int(code), bound, group, f)
                r.update(status=status, first=first, exit=int(code), seconds=int(sec), sha=h)
            (d / "answers.json").write_text(json.dumps(todo, indent=2))
            print(group, Counter((k >= 1000, r["status"], r["exit"]) for k, r in todo.items()))


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
