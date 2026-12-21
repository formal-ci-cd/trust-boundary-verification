"""Offline replay of v163. No remote input or evaluation of workflow code."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
STAGES = [
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
]
NAMES = ["source.yml", "reader.yml", "settings.json"]
LIMIT = 120


def need(ok, where):
    if not ok:
        raise ValueError(where)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def dump(p, data):
    with p.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def read(b):
    def unique(pairs):
        d = dict(pairs)
        need(len(d) == len(pairs), "duplicate JSON field")
        return d

    return json.loads(b, object_pairs_hook=unique)


def load_index(d):
    pin = read((V / "v163/summary.json").read_bytes())
    index = read((d / "index.json").read_bytes())
    need(
        len(index) == 1000
        and sha(json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
        == pin["index"],
        "input registry",
    )
    return index


def run(argv, d, stem, control=None):
    start = time.monotonic()
    with (d / (stem + ".log")).open("xb") as f:
        try:
            p = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL if control is None else None,
                input=control,
                cwd=d,
                stdout=f,
                stderr=subprocess.STDOUT,
                timeout=LIMIT,
                check=False,
            )
            code = p.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    return {
        "cmd": list(map(str, argv)),
        "code": code,
        "ms": round((time.monotonic() - start) * 1000, 2),
    }


def query(m, r):
    if r["question"] == "medium":
        need([o["id"] for o in m["objects"]] == ["object_0"], "cache id")
        return {"save": "object_0", "transfer": "transfer"}
    need(m["primary_property"] == "no_pr_object_restored", "primary")
    spec = dict(zip(["start", "save", "p2", "write"], STAGES, strict=True))
    jobs = m["ir"]["jobs"]
    obj = {o["id"]: o for o in m["objects"]}
    h = m["run_pair"]["object_restorations"]
    for receipt in m["object_receipts"]:
        src = jobs[obj[receipt["object"]]["job"]]
        dst = jobs[receipt["job"]]
        tag = "path_" + dst["id"] + "_" + src["id"]
        need(
            src["run"] == 0
            and dst["run"] == 1
            and tag not in spec
            and re.fullmatch("path_[a-z]+_[a-z]+", tag),
            "binding",
        )
        spec[tag] = h[receipt["received"]]
    need(
        len(spec) == 4 + len(h) and len(set(spec.values())) == len(spec) and h, "alias"
    )
    return spec


def model(text, r, spec):
    prefix, sep, suffix = text.partition("CTLSPEC NAME")
    need(
        sep
        and all(
            line.startswith(sep) for line in (sep + suffix).splitlines() if line.strip()
        ),
        "original queries",
    )
    if r["no_cancel"]:
        prefix += "\nTRANS cancel_job = 0\n"
    expr = {"initial": "TRUE", **spec}
    return (
        prefix
        + "\nDEFINE\n"
        + "".join(f"  req165_{k} := {v};\n" for k, v in expr.items())
        + "".join(f"CTLSPEC AG !req165_{k};\n" for k in expr)
    )


def commands(spec):
    return (
        "read_model -i query.smv\ngo\n"
        + "".join(
            f'echo START_{n}\ncheck_invar -s backward -p "!req165_{n}"\n'
            for n in ["initial", *spec]
        )
        + "echo DONE165\nquit -x\n"
    ).encode()


def inputs(src, k, r):
    files = {name: (src / "inputs" / k / name).read_bytes() for name in NAMES}
    need(
        [sha(v) for v in files.values()]
        == [r[f] for f in ("source", "reader", "scenario")],
        k,
    )
    return files


def one(src, d, b, k, r):
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        wd = Path(tmp)
        for n, v in inputs(src, k, r).items():
            (wd / n).write_bytes(v)
        opts = (
            ["--trace-object-receipts"]
            if r["question"] == "medium"
            else ["--trace-run-pair", "0:1", "--trace-pr-placement", "objects"]
        )
        results = {
            "build": run(
                [
                    b,
                    "compile",
                    *NAMES[:2],
                    "--scenario",
                    NAMES[2],
                    *opts,
                    "--output",
                    "pair.smv",
                ],
                wd,
                "build",
            )
        }
        if results["build"]["code"] == 0:
            m = read((wd / "pair.smv.map.json").read_bytes())
            spec = query(m, r)
            (wd / "query.smv").write_text(model((wd / "pair.smv").read_text(), r, spec))
            control = commands(spec)
            (wd / "commands").write_bytes(control)
            results["ctl"] = run(["NuSMV", "-dynamic", "-ctt", "query.smv"], wd, "ctl")
            results["bdd"] = run(["NuSMV", "-dynamic", "-int"], wd, "bdd", control)
        dump(wd / "runs.json", results)
        archive = d / (k + ".zip")
        with zipfile.ZipFile(
            archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
        ) as z:
            for f in sorted(wd.iterdir()):
                z.write(f, f.name)
        return sha(archive.read_bytes())


def main():
    p = argparse.ArgumentParser()
    for n in ("source", "dest", "binary"):
        p.add_argument(n, type=Path)
    a = p.parse_args()
    b = a.binary.resolve()
    idx = load_index(a.source)
    solver = Path(shutil.which("NuSMV"))
    meta = {
        "solver": sha(solver.read_bytes()),
        "binary": sha(b.read_bytes()),
        "timeout": LIMIT,
        "n": len(idx),
    }
    a.dest.mkdir()
    dump(a.dest / "meta.json", meta)
    keys = sorted(idx)
    with ThreadPoolExecutor(4) as pool, (a.dest / "archive.jsonl").open("x") as f:
        for i, (k, h) in enumerate(
            zip(
                keys,
                pool.map(lambda k: one(a.source, a.dest, b, k, idx[k]), keys),
                strict=True,
            ),
            1,
        ):
            print(json.dumps([k, h]), file=f, flush=True)
            if i % 100 == 0:
                print(i, flush=True)
    need(
        meta["binary"] == sha(b.read_bytes())
        and meta["solver"] == sha(solver.read_bytes()),
        "binary drift",
    )


if __name__ == "__main__":
    main()
