"""Test changed receiver permissions and producer-token conditions, using the same CLI as v470."""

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
sys.path[:0] = [str(V / v) for v in ("v471", "v467")]
from inputs471 import PILOT_IDS, TOTAL, at, encode, inputs, key, sha
from measure467 import TOOLS, compile_verify, dump, read, require

PILOT = set(PILOT_IDS)
SIZE = 384


def sources():
    return {
        p: sha((V / p).read_bytes())
        for p in (
            "v467/measure467.py",
            "v468/inputs468.py",
            "v468/forecast468.py",
            "v471/inputs471.py",
            "v471/forecast471.py",
            "v471/README.md",
            "v473/plan.md",
            "v473/controls473.py",
        )
    }


def fingerprint(y):
    return sha(encode({n: sha(v) for n, v in y.items()}))


def indices(g):
    require(g in ("pilot", "rest"), "stage")
    return (
        list(PILOT_IDS) if g == "pilot" else [n for n in range(TOTAL) if n not in PILOT]
    )


def register(work):
    from forecast471 import forecasts

    work.mkdir()
    counters = Counter()
    h = sha256()
    with (
        (work / "expected.gz").open("xb") as f,
        gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as stream,
    ):
        for n, (i, bits) in zip(range(TOTAL), forecasts(), strict=True):
            args = at(n)
            require(n == i and len(bits) == 75 and set(bits) <= {"0", "1"}, i)
            counters["-".join([*args[1:], bits[:3]])] += 1
            line = encode([i, fingerprint(inputs(*args)), bits])
            stream.write(line)
            h.update(line)
    doc = {
        "tools": TOOLS,
        "files": sources(),
        "inputs_and_predictions": h.hexdigest(),
        "controls": dict(counters),
        "pilot": len(PILOT),
        "total": TOTAL,
    }
    dump(work / "registered.json", doc)
    print(doc["controls"], doc["inputs_and_predictions"], flush=True)


def open_forecast(work):
    pinned = read((D / "registered.json").read_bytes())
    require(
        pinned == read((work / "registered.json").read_bytes())
        and pinned["files"] == sources()
        and pinned["tools"] == TOOLS,
        "pin",
    )
    payload = gzip.decompress((work / "expected.gz").read_bytes())
    require(sha(payload) == pinned["inputs_and_predictions"], "expectations")
    return [read(line) for line in payload.splitlines()]


def one(params):
    folder, b, i = params
    args = at(i)
    k = key(*args)
    y = inputs(*args)
    obs = compile_verify(folder, b, k, y, "abcd")
    require(obs[0] == k, k)
    return [i, fingerprint(y), *obs[1:]]


def verify(batch, reference, ids):
    require(
        batch["tools"] == TOOLS
        and batch["duration"] > 0
        and batch["files"] == sources(),
        "cohort",
    )
    totals = Counter()
    diff = []
    for i, row in zip(ids, batch["rows"], strict=True):
        require(row[0] == i and reference[i][:2] == row[:2], i)
        totals["inputs"] += 1
        if row[2] != "ok":
            totals["unknown"] += 1
            diff.append(row)
            continue
        require(
            len(row[3]) == 75
            and set(row[3]) <= {"0", "1"}
            and all(len(bytes.fromhex(d)) == 32 for d in row[4:8])
            and row[8] >= 131
            and min(row[9:]) > 0,
            i,
        )
        totals.update(complete=1, compared=75, queries=row[8])
        if row[3] != reference[i][2]:
            totals["different"] += 1
            diff.append([i, reference[i][2], row[3]])
    return totals, diff


def trial(work, b, g, workers, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(1 <= workers <= 16, "workers")

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    ref = open_forecast(work)
    if g == "rest":
        first = read((work / "pilot/report.json").read_bytes())
        require(
            first["counts"]["complete"] == len(PILOT)
            and first["files"] == sources()
            and not first["issues"],
            "pilot",
        )
    ids = indices(g)
    folder = work / g
    folder.mkdir(exist_ok=True)
    total = Counter()
    issues = []
    marks = []
    elapsed = 0.0
    with ProcessPoolExecutor(workers) as pool:
        for n in range(0, len(ids), SIZE):
            part = ids[n : n + SIZE]
            path = folder / f"{n:06d}.json.gz"
            if not path.exists():
                require(not audit and tools() == TOOLS, "missing or changed executable")
                start = time.monotonic()
                records = list(pool.map(one, ((folder, b, i) for i in part)))
                output = {
                    "tools": TOOLS,
                    "files": sources(),
                    "workers": workers,
                    "duration": round(time.monotonic() - start, 3),
                    "rows": records,
                }
                tmp = folder / f".{time.time_ns()}-{n}.tmp"
                with tmp.open("xb") as f:
                    f.write(gzip.compress(encode(output), compresslevel=1, mtime=0))
                path.hardlink_to(tmp)
                tmp.unlink()
            raw = path.read_bytes()
            marks.append(sha(raw))
            batch = read(gzip.decompress(raw))
            counts, diff = verify(batch, ref, part)
            elapsed += batch["duration"]
            issues.extend(diff)
            total.update(counts)
            if n % (SIZE * 12) == 0 or diff or len(part) < SIZE:
                print(g, total, round(elapsed, 1), diff[:1], flush=True)
    result = {
        "stage": g,
        "counts": dict(total),
        "issues": issues,
        "seconds": round(elapsed, 3),
        "batches": marks,
        "tools": tools(),
        "files": sources(),
    }
    if not audit:
        dump(folder / "report.json", result)
    require(
        read((folder / "report.json").read_bytes()) == result and tools() == TOOLS,
        "replay",
    )


if __name__ == "__main__":
    if sys.argv[1] == "register":
        register(Path(sys.argv[2]))
    else:
        root, b, g, n, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "flags")
        trial(Path(root), Path(b).resolve(), g, int(n), bool(opts))
