"""Read only the specified experiment files. No extraction of archive paths."""

import gzip
import json
import sys
import tarfile
from pathlib import Path

from cohort_v3 import digest, load
from edge import COMMAND, parse, sha
from structure_v2 import REQUEST, witness


def require(ok, label):
    if not ok:
        raise ValueError(label)


def files(archive, names):
    with tarfile.open(archive, mode="r:gz") as stream:
        members = stream.getmembers()
        require(
            len(members) == len(names) and {m.name for m in members} == names, "unexpected archive"
        )
        require(
            all(m.isfile() and m.size <= 64 * 1024 * 1024 for m in members), "wrong file or size"
        )
        return {m.name: stream.extractfile(m).read() for m in members}


def result(data, code):
    if code == 124:
        return "timeout"
    if code:
        return "process-error"
    return parse(data.decode())


def optimized(root, archive):
    names = {f"{i}/{file}" for i in (238, 328) for file in ("request", "solver.log", "stats")}
    record = files(archive, names)
    rows = {}
    for i in ("238", "328"):
        log = record[i + "/solver.log"]
        require(record[i + "/request"] == COMMAND, "different queries")
        stats = record[i + "/stats"].decode().splitlines()
        rc, elapsed = map(int, stats[0].split())
        require(sha(log) == stats[-1].split()[0], "output digest mismatch")
        model = root / "priority" / i
        payload = gzip.decompress((model / "model.smv.gz").read_bytes())
        expected = {
            "238": "396823052a1c42c01ba088743c1325b026ff084bf6b322b98622416b6412535c",
            "328": "9bc69904b6f66f998c542210936636de498c4fa871ec838daf5c83ff46a8076a",
        }
        require(sha(payload) == expected[i], "model mismatch")
        manifest = load(model / "source.smv.map.json")
        rows[i] = dict(
            exit=rc,
            elapsed_seconds=elapsed,
            status=result(log, rc),
            cgroup_peak_bytes=int(stats[1]) if len(stats) == 3 else None,
            log_sha256=sha(log),
            model_sha256=expected[i],
            size=(model / "source.smv").stat().st_size,
            jobs=len(manifest["ir"]["jobs"]),
            auxiliary_inputs=sum(k.startswith("cache_max_") for k in manifest["variables"]),
        )
    return dict(compiler=digest(root / "constraint"), query_sha256=sha(COMMAND), runs=rows)


def long_run(archive):
    data = files(
        archive, {"solver.log", "stats.txt", "request.txt", "docker-state", "cgroup-peak-bytes"}
    )
    require(data["request.txt"] == REQUEST, "different original question")
    rc, oom = data["docker-state"].decode().split()
    meta, sig = data["stats.txt"].decode().splitlines()
    require(sig.split()[0] == sha(data["solver.log"]), "log integrity")
    require("exit=" + rc == meta.split()[0], "exit mismatch")
    status = (
        "timeout"
        if rc == "124"
        else "process-error"
        if rc != "0"
        else witness(data["solver.log"].decode())
    )
    return dict(
        exit=int(rc),
        elapsed_seconds=int(meta.split("elapsed=")[1]),
        oom=oom,
        log_sha256=sig.split()[0],
        status=status,
        cgroup_peak_bytes=int(data["cgroup-peak-bytes"]),
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if sys.argv[2] == "priority":
        output = optimized(root, root / "priority-traces.tgz")
    elif sys.argv[2] == "long":
        output = long_run(root / "long-trace.tgz")
    else:
        raise ValueError("unexpected trial")
    print(json.dumps(output, indent=2))
