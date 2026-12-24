"""Run all registered mixed, serial and parallel controls after the skip-order change."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / s) for s in ("v368", "v372")]
import contrast368 as reference
from missing372 import inputs, mixed
from test366 import digest, dump, encode, read, require
from verify372 import registered

BIN = "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020"
PIN = [BIN, mixed.full.SOLVER]


def reg():
    jobs = {}
    for name, registrar, recipe in (
        ("v366", mixed.panel, mixed.reference.inputs),
        ("v372", registered, inputs),
    ):
        first, rows = registrar()
        ref = read(gzip.decompress((D.parent / name / "results.json.gz").read_bytes()))
        require(
            ref["tools"] == reference.TOOLS and ref["rows"].keys() == rows.keys(),
            "source",
        )
        for key, row in rows.items():
            require(key not in jobs, key)
            jobs[key] = (None, row, recipe(key), ref["rows"][key], key in first)
    old = read(gzip.decompress((D.parent / "v368/results.json.gz").read_bytes()))
    require(old["tools"] == reference.TOOLS, "old controls")
    for key, (control, row, y) in reference.scenarios().items():
        require(key not in jobs, key)
        jobs[key] = (
            control,
            row,
            y,
            old["controls"][key],
            key.rsplit("-", 1)[0] in mixed.full.PILOT,
        )
    require(
        len(jobs) == 8400
        and len({tuple(sorted(c[1]["inputs"].items())) for c in jobs.values()}) == 8400,
        "unique",
    )
    return jobs


def check(data, items):
    require(data["tools"] == PIN and data["rows"].keys() == items.keys(), "packet")
    stats = Counter()
    err = []
    for key, (bits, model, meta, probe, log) in data["rows"].items():
        mode, record, _, prior, _ = items[key]
        mode = mode or "mixed"
        require(
            all(len(bytes.fromhex(v)) == 32 for v in [model, meta, probe, log]), "hash"
        )
        stats[mode, "settings"] += 1
        stats[mode, "questions"] += len(bits)
        stats[mode, "model"] += model != prior[1]
        stats[mode, "map"] += meta != prior[2]
        targets = record["expected"]
        require(
            len(bits) == len(targets) == len(prior[0]) and set(bits) <= set("01"),
            "answers",
        )
        for n, b, old in zip(sorted(targets), bits, prior[0], strict=True):
            if b != old or (b == "1") != targets[n]:
                err.append((key, n, b, old))
            if b == "1" and n in (
                "no_pr_object_restored",
                "no_pr_artifact_boundary",
                "sender_failed",
                "terminal_without_receipt",
                "no_boundary_outcome_saved_entry_branch",
            ):
                stats[mode, n] += 1
    print(len(items), len(err), err[:2], dict(sorted(stats.items())), flush=True)
    require(not err, "mismatch")


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PIN and group in ("pilot", "main"), "version")
    items = reg()
    if group == "main":
        prior = read((root / "pilot/results.json").read_bytes())
        check(prior, {k: r for k, r in items.items() if r[-1]})
    chosen = {k: v for k, v in items.items() if v[-1] == (group == "pilot")}
    path = root / group
    if not audit:
        path.mkdir()

    def task(k):
        mode, rec, y, _, _ = items[k]
        return mixed.one(path, b, k, rec, audit, control=mode, files=y)

    data = {"tools": PIN, "rows": {}}
    with ThreadPoolExecutor(5) as pool:
        for k, row in zip(chosen, pool.map(task, chosen), strict=True):
            data["rows"][k] = row
            if len(data["rows"]) % 1000 == 0:
                print(len(data["rows"]), flush=True)
    require(tools() == PIN, "version changed")
    if not audit:
        dump(path / "results.json", data)
    require(read((path / "results.json").read_bytes()) == data, "log")
    check(data, chosen)
    if group == "main":
        data["rows"].update(prior["rows"])
        check(data, items)
        p = root / "results.json.gz"
        if not audit:
            p.write_bytes(gzip.compress(encode(data), mtime=0))
        require(read(gzip.decompress(p.read_bytes())) == data, "packet")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(gzip.decompress((D / "results.json.gz").read_bytes())), reg())
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
