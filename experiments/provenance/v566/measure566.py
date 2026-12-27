"""Repeat compilation and direct model checking of the exact controlled pairs. No remote calls."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v564"), str(V / "v554"), str(V / "v539")]
from check554 import verified
from inputs564 import TAGS, digest, encode, need
from score539 import stats


def read(path):
    return json.loads(path.read_bytes())


def call(args, d):
    a = time.perf_counter_ns()
    x = subprocess.run(
        args,
        cwd=d,
        timeout=60,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    )
    return x.stdout, round((time.perf_counter_ns() - a) / 1e6, 3)


def run(b, source, out):
    out.mkdir()
    solver = Path(shutil.which("NuSMV"))
    wrap = out / "wrapper"
    wrap.write_bytes(
        ("#!" + sys.executable + "\n").encode() + (V / "v539/rss539.py").read_bytes()
    )
    wrap.chmod(0o700)
    os.environ["REAL_SOLVER"] = str(solver)
    cert = read(V / "v564/records.json")["rows"]["observed"]
    records = {k: [] for k in TAGS}
    for cycle in range(3):
        for k in TAGS if cycle != 1 else reversed(TAGS):
            data = cert[k]
            original = source / (k + "-observed")
            tmp = out / f"{cycle}-{k}"
            tmp.mkdir()
            for f, h in data["inputs"].items():
                blob = (original / f).read_bytes()
                need(digest(blob) == h, "same input")
                (tmp / f).write_bytes(blob)
            _, comp = call(
                [
                    b,
                    "compile",
                    "source.yml",
                    "reader.yml",
                    "--scenario",
                    "settings.json",
                    "--output",
                    "pair.smv",
                ],
                tmp,
            )
            need(
                digest((tmp / "pair.smv").read_bytes()) == data["model"],
                "model identity",
            )
            target = (original / "trace.smv").read_bytes()
            need(digest(target) == data["probe"], "probe identity")
            (tmp / "trace.smv").write_bytes(target)
            os.environ["RSS_FILE"] = str(tmp / "nu.json")
            measured = cycle == 2
            result, dt = call(
                [wrap if measured else solver, "-dcx", "-ctt", "trace.smv"], tmp
            )
            (tmp / "log").write_bytes(result)
            need(
                verified(result) == verified((original / "trace.log").read_bytes())
                and len(verified(result)) == 13,
                "raw answers",
            )
            row = {"compile_ms": comp, "elapsed_ms": dt}
            if measured:
                info = read(tmp / "nu.json")
                need(info["exit"] == 0 and info["bytes"] > 0, "rss")
                row.update(max_solver_bytes=info["bytes"])
            records[k].append(row)
    return {
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "cases": records,
    }


def summarize(doc):
    need(
        set(doc["cases"]) == set(TAGS)
        and all(len(row) == 3 for row in doc["cases"].values()),
        "timing",
    )
    return {
        k: stats(
            [
                trial[k] / scale
                for rows in doc["cases"].values()
                for trial in rows[start:end]
            ]
        )
        for k, scale, start, end in [
            ("compile_ms", 1, 0, 2),
            ("elapsed_ms", 1, 0, 2),
            ("max_solver_bytes", 1048576, 2, 3),
        ]
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        x = run(*(Path(v).resolve() for v in sys.argv[1:]))
        (Path(sys.argv[3]) / "hosted-times.json").write_bytes(encode(x))
    else:
        x = read(D / "hosted-times.json")
    print(summarize(x))
