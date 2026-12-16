"""Run only initialization and ordering on the unmodified measurement model."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path


def check(flag, reason):
    if not flag:
        raise ValueError(reason)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def decode(data, code):
    t = data.decode(errors="replace").replace("NuSMV > ", "")
    if code or re.search(
        r"error|aborting|undefined|not well typed|unknown command", t, re.IGNORECASE
    ):
        return "unknown"
    if re.findall(r"^(INITCHECK|SAVECHECK|COMPLETE) *$", t, re.MULTILINE) != [
        "INITCHECK",
        "SAVECHECK",
        "COMPLETE",
    ]:
        return "unknown"
    a, b = t.split("SAVECHECK")
    if not re.search(r"-> State: 1\.1 <-", a):
        return "unknown"

    def answers(x):
        return re.findall(r"^-- invariant (\S+) +is (true|false) *$", x, re.MULTILINE)

    if answers(a) != [("FALSE", "false")]:
        return "unknown"
    if answers(b) == [("!v3_wrong_order", "true")]:
        return "proved"
    if answers(b) == [("!v3_wrong_order", "false")] and "-> State: 2.1 <-" in b:
        return "counterexample"
    return "unknown"


def pack(d, files):
    pin = d / "SHA256SUMS"
    pin.write_text("".join(sha(f) + "  " + f.name + "\n" for f in files))
    with tarfile.open(d / "input.tar.gz", "x:gz") as out:
        for f in [*files, pin]:
            out.add(f, arcname=f.name)
    print(d, len((d / "order").read_text().splitlines()), sha(pin))


def main(v5, d, mode):
    check(mode in {"prepare", "finish", "finish-ms"}, "explicit elapsed-time units")
    prev = v5 / "c5/object"
    req = (prev / "commands").read_bytes().split(b"echo LIVE\n")[0] + b"echo COMPLETE\nquit\n"
    check(req.count(b"check_invar_bmc_inc") == 2 and b"!v3_wrong_order" in req, "requests")
    case = read(v5 / "c5/initial.json")["object"]["238"]
    check(sha(prev / "238.smv") == case["model"] and case["invariant"] == "unknown", "identity")
    if mode == "prepare":
        d.mkdir()
        for key, expected in [
            ("normal", "proved"),
            ("skip", "proved"),
            ("initial", "counterexample"),
        ]:
            wd = d / key
            wd.mkdir()
            shutil.copyfile(v5 / "clean-v4/controls" / key / "object.smv", wd / "model.smv")
            x = subprocess.run(
                ["NuSMV", "-int"],
                cwd=wd,
                input=req,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=90,
                check=False,
            )
            (wd / "solver.log").write_bytes(x.stdout)
            check(decode(x.stdout, x.returncode) == expected, key)
            for raw, code in [
                (x.stdout, 124),
                (x.stdout + b"TYPE ERROR", 0),
                (x.stdout.replace(b"COMPLETE", b""), 0),
                (x.stdout.replace(b"!v3_wrong_order", b"!wrong"), 0),
            ]:
                check(decode(raw, code) == "unknown", "tamper")
        (d / "commands").write_bytes(req)
        (d / "order").write_text("238\n")
        shutil.copyfile(prev / "238.smv", d / "238.smv")
        pack(d, [d / "commands", d / "order", d / "238.smv"])
    else:
        check((d / "commands").read_bytes() == req and sha(d / "238.smv") == case["model"], "drift")
        with tarfile.open(d / "traces.tgz") as arc:
            log = arc.extractfile("./238/solver.log").read()
            samples = [
                int(line.split()[1])
                for line in arc.extractfile("./238/rss-kib").read().splitlines()
            ]
            code, sec, h, name = arc.extractfile("./238/status").read().decode().split()
            check(name == "solver.log" and h == hashlib.sha256(log).hexdigest(), "log")
        out = {
            "model": case["model"],
            "commands": sha(d / "commands"),
            "status": decode(log, int(code)),
            "exit": int(code),
            "seconds": int(sec) if mode == "finish" else int(sec) / 1000,
            "samples": len(samples),
            "hwm_kib": max(samples, default=None),
            "log": h,
        }
        print(out)
        (d / "result.json").write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
