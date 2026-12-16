"""Local equivalent of xeon.sh for our generated batches. No service, network, or YAML execution.
Only pass a batch you created. NuSMV command files are programs. RSS is unavailable here.
"""

import argparse
import hashlib
import re
import subprocess
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from long_order import check, sha


def one(batch, parent, n, timeout):
    d = parent / n
    d.mkdir()
    (d / "model.smv").symlink_to(batch / (n + ".smv"))
    req = batch / (n + ".in")
    if not req.exists():
        req = batch / "commands"
    commands = req.read_bytes()
    trace = batch / (n + ".xml")
    if trace.exists():
        key = f"/input/{n}.xml".encode()
        check(commands.count(key) == 1, "replay")
        (d / "proof.xml").symlink_to(trace)
        commands = commands.replace(key, b"proof.xml")
    start = time.monotonic_ns()
    try:
        p = subprocess.run(
            ["NuSMV", "-int"],
            input=commands,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=d,
            timeout=timeout,
            check=False,
        )
        code, raw = p.returncode, p.stdout
    except subprocess.TimeoutExpired as err:
        code, raw = 124, err.stdout or b""
    elapsed = (time.monotonic_ns() - start) // 1000000
    (d / "status").write_text(f"{code} {elapsed}\n{hashlib.sha256(raw).hexdigest()}  solver.log\n")
    (d / "solver.log").write_bytes(raw)
    (d / "rss-kib").write_text("")
    return d


def run(batch, workers, timeout):
    pins = {}
    for entry in (batch / "SHA256SUMS").read_text().splitlines():
        h, name = entry.split("  ")
        check(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name)
            and name not in pins
            and sha(batch / name) == h,
            "manifest",
        )
        pins[name] = h
    ids = (batch / "order").read_text().splitlines()
    check(ids and len(set(ids)) == len(ids) and "order" in pins, "order")
    for n in ids:
        check(re.fullmatch("[0-9]+", n) and n + ".smv" in pins, "model")
        req = n + ".in" if (batch / (n + ".in")).exists() else "commands"
        check(
            req in pins and (not (batch / (n + ".xml")).exists() or n + ".xml" in pins), "unpinned"
        )
    out = batch / "traces.tgz"
    check(not out.exists(), "existing results")
    with tempfile.TemporaryDirectory(dir=batch) as tmp, ThreadPoolExecutor(workers) as pool:
        parent = Path(tmp)
        with tarfile.open(parent / "traces.tgz", "x:gz") as tar:
            for d in pool.map(lambda n: one(batch, parent, n, timeout), ids):
                for f in ("solver.log", "status", "rss-kib"):
                    tar.add(d / f, arcname=f"./{d.name}/{f}")
        out.hardlink_to(parent / "traces.tgz")
    print(batch, len(ids), sha(out))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch", type=Path)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--timeout", type=int, default=300)
    a = p.parse_args()
    check(a.workers > 0 and a.timeout > 0, "limits")
    run(a.batch.resolve(), a.workers, a.timeout)
