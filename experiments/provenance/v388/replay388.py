"""Recompile fixed synthetic pairs. No solver invocation or network I/O."""

import gzip
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
V = HERE.parent
sys.path[:0] = [str(V / "v375"), str(V / "v377")]
from conditional377 import representatives
from run375 import MODES, inputs, need, questions, read, template

BINARY = "70c1bbf28748468c72e29c23565b22e3d76560faed6df93a7052a45f666b947e"
FLAG = "require_successful_ancestors"
WORKERS = 4
SOURCE = ("source.yml", "reader.yml", "settings.json")
EXAMPLES = ("0004014-a", "0004014-e", "0104400-b", "0000004-d", "0000014-d")
METADATA = {
    "v375": "16831f9101b45b61686393041eeed4fda02b955a19addc72447f743e627bbd7e",
    "v380": "023b858897f5f0a6728cde5c6cd121a17391bedcaaa9db1d8d15d8ce4c660d58",
}


def sha(data):
    return sha256(data).hexdigest()


def metadata():
    docs = []
    for tag, h in METADATA.items():
        b = (V / tag / "expected.json").read_bytes()
        need(sha(b) == h, tag)
        docs.append(read(b))
    a, b = docs
    need(
        a["labels"] == b["labels"] == sorted(set(a["labels"]))
        and len(a["labels"]) == 48,
        "labels",
    )
    need(a["pilot"] == b["pilot"] and len(set(a["pilot"])) == 102, "pilot")
    return a["labels"], set(a["pilot"]) | {f"{p}-{m}" for p in EXAMPLES for m in MODES}


def keys(phase):
    labels, pilot = metadata()
    full = [f"{c:07x}-{t:x}-{m}" for c, t in representatives() for m in MODES]
    need(
        phase in ("pilot", "full")
        and len(full) == len(set(full)) == 53760
        and pilot <= set(full),
        "panel",
    )
    return labels, sorted(pilot) if phase == "pilot" else full


def variants(k):
    first = inputs(k)
    cfg = read(first["settings.json"])
    need(set(first) == set(SOURCE) and FLAG not in cfg, k)
    other = {**first, "settings.json": template.encode({**cfg, FLAG: True})}
    return first, other


def one(root, binary, labels, k):
    reports = []
    peak = 0
    for flag, y in zip((False, True), variants(k), strict=True):
        with TemporaryDirectory(dir=root) as td:
            wd = Path(td)
            for name in SOURCE:
                (wd / name).write_bytes(y[name])
            cmd = [
                str(binary),
                "compile",
                *SOURCE[:2],
                "--scenario",
                SOURCE[-1],
                "--output",
                "pair.smv",
            ]
            p = subprocess.run(
                cmd,
                cwd=wd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=90,
            )
            need(p.returncode == 0, (k, p.stdout[-400:]))
            need(all((wd / n).read_bytes() == y[n] for n in SOURCE), "input mutated")
            raw = (wd / "pair.smv").read_bytes()
            mapping = (wd / "pair.smv.map.json").read_bytes()
            m = read(mapping)
            need(
                m.get(FLAG, False) is flag
                and read(y[SOURCE[-1]]).get(FLAG, False) is flag,
                k,
            )
            # Only the list of labels, in its registered order, is required.
            probe, props = questions(k, m, raw, dict.fromkeys(labels))
            need(
                sorted(props) == labels
                and probe.count(b"CTLSPEC ") == 49
                and probe.count(b"CTLSPEC FALSE;") == 1,
                k,
            )
            need(
                probe.startswith(raw.partition(b"CTLSPEC NAME ")[0]),
                "transition prefix",
            )
            reports.append([sha(raw), sha(mapping), sha(probe)])
            peak = max(peak, sum(f.stat().st_blocks * 512 for f in wd.iterdir()))
    return [k, *reports], peak


def manifest():
    rels = set()
    for mod in tuple(sys.modules.values()):
        p = getattr(mod, "__file__", None)
        if p:
            path = Path(p).resolve()
            if path.is_relative_to(V):
                rel = path.relative_to(V).as_posix()
                need(re.fullmatch(r"v\d+/[A-Za-z0-9_]+\.py", rel), rel)
                rels.add(rel)
    rels.update(f"{tag}/expected.json" for tag in METADATA)
    return sorted(rels)


def execute(phase, binary, out):
    need(sha(binary.read_bytes()) == BINARY, "binary")
    labels, items = keys(phase)
    out.mkdir()
    free = shutil.disk_usage(out).free
    need(free > 512 * 1024 * 1024, "insufficient workspace")
    start = time.monotonic()
    maximum = 0
    count = 0
    stream = sha256()

    def work(k):
        return one(out, binary, labels, k)

    with (
        (out / "hashes.jsonl.gz").open("xb") as f,
        gzip.GzipFile(fileobj=f, mode="wb", compresslevel=1, mtime=0) as gz,
        ThreadPoolExecutor(WORKERS) as pool,
    ):
        for low in range(0, len(items), 256):
            for row, storage in pool.map(work, items[low : low + 256]):
                data = template.encode(row)
                gz.write(data)
                stream.update(data)
                count += 1
                maximum = max(maximum, storage)
            if count % 4096 == 0 or count == len(items):
                print(count, round(time.monotonic() - start, 3), flush=True)
    sec = round(time.monotonic() - start, 4)
    need(
        sha(binary.read_bytes()) == BINARY and count == len(items), "tools or coverage"
    )
    compressed = (out / "hashes.jsonl.gz").read_bytes()
    info = {
        "phase": phase,
        "bin": BINARY,
        "pairs": count,
        "compilations": 2 * count,
        "labels": sha(template.encode(labels)),
        "workers": WORKERS,
        "seconds": sec,
        "free_at_start_bytes": free,
        "peak_allocated_files_per_temp_dir": maximum,
        "compressed_bytes": len(compressed),
        "file_sha": sha(compressed),
        "rows_sha": stream.hexdigest(),
    }
    with (out / "run.json").open("x") as f:
        json.dump(info, f, sort_keys=True, indent=2)
        f.write("\n")
    print(info, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--files"]:
        for name in manifest():
            print("experiments/provenance/" + name)
    else:
        execute(sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
