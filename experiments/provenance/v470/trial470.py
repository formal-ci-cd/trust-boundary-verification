"""Stream a committed holdout. Persist each completed batch and verify its identity on resume."""

import gzip
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v468", "v467")]
from inputs468 import PILOT_IDS, TOTAL, at, encode, inputs, key, sha
from measure467 import TOOLS, compile_verify, dump, read, require

PILOT = set(PILOT_IDS)
GROUP = 256


def origins():
    return {
        p.name: sha(p.read_bytes())
        for p in (
            V / "v468/inputs468.py",
            V / "v468/forecast468.py",
            V / "v468/plan.md",
            V / "v467/measure467.py",
            Path(__file__),
        )
    }


def signature(y):
    return sha(encode({n: sha(v) for n, v in y.items()}))


def ids(g):
    require(g in ("pilot", "rest"), "group")
    return (
        list(PILOT_IDS) if g == "pilot" else [i for i in range(TOTAL) if i not in PILOT]
    )


def calculate(root):
    from forecast468 import forecasts

    root.mkdir()
    h = sha256()
    forecasts_hash = sha256()
    totals = Counter()
    start = time.monotonic()
    with (
        (root / "expected.gz").open("xb") as out,
        gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as stream,
    ):
        for expected_i, (i, bits) in zip(range(TOTAL), forecasts(), strict=True):
            require(i == expected_i and len(bits) == 75 and set(bits) <= {"0", "1"}, i)
            a = at(i)
            sig = signature(inputs(*a))
            h.update(encode([i, key(*a), sig, i in PILOT]))
            forecasts_hash.update(encode([i, bits]))
            totals[bits[:3]] += 1
            stream.write(encode([i, sig, bits]))
            if i and i % 32768 == 0:
                print(i, round(time.monotonic() - start, 1), flush=True)
    info = {
        "origins": origins(),
        "scope": TOTAL,
        "pilot": len(PILOT),
        "inputs": h.hexdigest(),
        "answers": forecasts_hash.hexdigest(),
        "counts": dict(totals),
        "gzip": sha((root / "expected.gz").read_bytes()),
    }
    dump(root / "registration.json", info)
    print(info, flush=True)


def registry(folder):
    info = read((folder / "registration.json").read_bytes())
    require(
        info == read((D / "registration.json").read_bytes())
        and info["origins"] == origins()
        and info["gzip"] == sha((folder / "expected.gz").read_bytes()),
        "registration",
    )
    with gzip.open(folder / "expected.gz") as f:
        ref = [read(line) for line in f]
    require(len(ref) == TOTAL and all(row[0] == i for i, row in enumerate(ref)), "ids")
    return ref


def one(params):
    work, b, i = params
    args = at(i)
    y = inputs(*args)
    k = key(*args)
    record = compile_verify(work, b, k, y, "abcd")
    require(record[0] == k, i)
    return [i, signature(y), *record[1:]]


def validate_batch(path, expected, reference):
    batch = read(gzip.decompress(path.read_bytes()))
    require(
        batch["tools"] == TOOLS
        and batch["duration"] > 0
        and batch["origins"] == origins(),
        path.name,
    )
    totals = Counter()
    issues = []
    for i, row in zip(expected, batch["rows"], strict=True):
        require(row[:2] == reference[i][:2], i)
        totals["inputs"] += 1
        if row[2] != "ok":
            totals["unanswered"] += 1
            issues.append(row)
            continue
        require(
            len(row) == 11
            and len(row[3]) == 75
            and set(row[3]) <= {"0", "1"}
            and all(len(bytes.fromhex(s)) == 32 for s in row[4:8])
            and row[8] >= 131
            and min(row[9:]) > 0,
            i,
        )
        totals.update(compared=75, queries=row[8], completed=1)
        if row[3] != reference[i][2]:
            totals["different_settings"] += 1
            totals["different_cells"] += sum(
                x != y for x, y in zip(row[3], reference[i][2], strict=True)
            )
            issues.append([i, row[3], reference[i][2]])
    return batch["duration"], totals, issues


def run(work, b, g, audit, workers):
    require(1 <= workers <= 16, "process limit")
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    ref = registry(work)
    if g == "rest":
        pilot = read((work / "pilot/report.json").read_bytes())
        require(
            not pilot["issues"]
            and pilot["tools"] == TOOLS
            and pilot["registration"] == origins()
            and pilot["counts"]["completed"] == len(PILOT),
            "pilot",
        )
    d = work / g
    d.mkdir(exist_ok=True)
    indices = ids(g)
    totals = Counter()
    errors = []
    hashes = []
    duration = 0.0
    with ProcessPoolExecutor(workers) as pool:
        for j in range(0, len(indices), GROUP):
            part = indices[j : j + GROUP]
            path = d / f"{j:06d}.json.gz"
            if not path.exists():
                require(not audit, ("missing", j))
                require(tools() == TOOLS, "changed binary")
                start = time.monotonic()
                rows = list(pool.map(one, ((d, b, i) for i in part)))
                elapsed = round(time.monotonic() - start, 3)
                record = {
                    "tools": TOOLS,
                    "duration": elapsed,
                    "origins": origins(),
                    "rows": rows,
                    "workers": workers,
                }
                tmp = d / f".{j:06d}-{time.time_ns()}.partial"
                with tmp.open("xb") as out:
                    out.write(gzip.compress(encode(record), compresslevel=1, mtime=0))
                path.hardlink_to(tmp)
                tmp.unlink()
            elapsed, counts, issues = validate_batch(path, part, ref)
            duration += elapsed
            totals.update(counts)
            errors.extend(issues)
            hashes.append(sha(path.read_bytes()))
            if j % 4096 == 0 or issues or len(part) < GROUP:
                print(g, dict(totals), round(duration, 1), issues[:1], flush=True)
    require(tools() == TOOLS, "versions")
    doc = {
        "tools": TOOLS,
        "registration": origins(),
        "stage": g,
        "counts": dict(totals),
        "seconds": round(duration, 3),
        "batches": hashes,
        "issues": errors,
    }
    if not audit:
        dump(d / "report.json", doc)
    require(doc == read((d / "report.json").read_bytes()), "audit")


if __name__ == "__main__":
    if sys.argv[1] == "register":
        calculate(Path(sys.argv[2]))
    else:
        work, b, g, n, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "parameters")
        run(Path(work), Path(b).resolve(), g, bool(flags), int(n))
