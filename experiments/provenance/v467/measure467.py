"""Independently check the ordered 57 observations and the 3x32 CTL declarations."""

import gzip
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v464", "v465", "v433")]
from inputs464 import PILOT, encode, inputs, key, settings, sha
from trial433 import PINS, dump, read, require, run, run_process

TOOLS = [(D.parent / "v456/compiler.sha256").read_text().strip(), PINS[1]]
META = D.parent / "v464/registered.json"
REG = "2ec10f94ba2bd11744a40e6950ed0bd9ffe59084cf83c963e169792cfc99055c"
OBS = [
    "no_pr_object_restored",
    "no_pr_object_restored_contents_write",
    "no_pr_artifact_boundary",
]


def panel(g):
    raw = META.read_bytes()
    require(sha(raw) == REG and g in ("pilot", "rest", "full"), "registration")
    h = sha256()
    out = []
    for a in settings():
        k = key(*a)
        signature = {n: sha(v) for n, v in inputs(*a).items()}
        h.update(encode([k, signature, k in PILOT]))
        if g == "full" or (g == "pilot") == (k in PILOT):
            out.append(a)
    require(
        h.hexdigest() == read(raw)["sha256"]["inputs"]
        and len(out) == {"pilot": 86, "rest": 29842, "full": 29928}[g],
        g,
    )
    return out


def bits(meta, r, n_senders):
    props = meta["properties"]
    raw = {p["expression"]: p["value"] for p in r["properties"]}
    require(
        len(raw) == len(r["properties"]) == len(props)
        and all(type(v) is bool for v in raw.values())
        and sum(n.startswith("no_delivery_") for n in props) == 32 * n_senders,
        "questions",
    )

    def truth(n):
        return not raw[props[n]]

    data = [truth(n) for n in OBS]
    names = ("gain", "plain", "missing")
    for i in range(n_senders):
        obj = f"object_{i}"
        initial = []
        for phase in ("saved", "sent"):
            base = f"no_delivery_{obj}_{phase}"
            point = r["deliveries"][obj][phase]
            reached = truth(base)
            shared = truth(base + "_same_initial")
            initial.append(shared)
            subset = [False] * 8
            subset[0] = truth(base + "_entry_stuck")
            subset[7] = truth(base + "_entry_three")
            groups = []
            for mask in range(8):
                labels = [label for j, label in enumerate(names) if mask & (1 << j)]
                if 0 < mask < 7:
                    subset[mask] = truth(base + "_entry_exact_" + "_".join(labels))
                if subset[mask]:
                    groups.append(labels)
            require(point["reachable"] == reached == bool(groups), "reach")
            if reached:
                require(
                    point["both_from_same_initial"] == shared
                    and point["from_entry"]["exact_endings"] == groups,
                    "closure",
                )
            else:
                require(
                    not shared
                    and "both_from_same_initial" not in point
                    and point["from_entry"] is None,
                    "unreachable",
                )
            data.extend(subset)
        data.extend(initial)
    require(len(data) == 3 + 18 * n_senders, "length")
    return "".join(str(int(x)) for x in data)


def one(item):
    root, b, a = item
    return compile_verify(root, b, key(*a), inputs(*a), "abc")


def compile_verify(root, b, k, y, senders):
    n_senders = len(senders)
    with TemporaryDirectory(dir=root) as path:
        d = Path(path)
        for n, v in y.items():
            (d / n).write_bytes(v)
        cmd = [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ]
        c = run(cmd, d, "build")
        if c["code"] != 0:
            return [k, "compile", (d / "build.log").read_text()[-180:]]
        model = (d / "pair.smv").read_bytes()
        mapping = (d / "pair.smv.map.json").read_bytes()
        meta = read(mapping)
        require(
            [j["id"] for j in meta["ir"]["jobs"]] == [*senders, "receive0", "receive1"],
            "jobs",
        )
        require(
            [(o["job"], o["step"], o["name"]) for o in meta["objects"]]
            == [(i, 1, "report") for i in range(n_senders)],
            "saves",
        )
        require(
            {(r["job"], r["object"]) for r in meta["object_receipts"]}
            == {
                (j, f"object_{i}")
                for j in (n_senders, n_senders + 1)
                for i in range(n_senders)
            },
            "locations",
        )
        require(
            [v["code"] for v in meta["ir"]["diagnostics"]]
            == ["cache-inventory-closed"],
            (k, "diagnostics"),
        )
        log = d / "verify.log"
        args = [
            str(b),
            "verify",
            "pair.smv",
            "--answers-only",
            "--job-order",
            "--monolithic",
            "--timeout",
            "180",
            "--log",
            "raw.log",
        ]
        obs = run_process(args, d, log, limit=210)
        if obs["timeout"] or obs["exit"]:
            return [k, "timeout" if obs["timeout"] else "exit", obs["log"]]
        r = read(log.read_bytes())
        require(
            r["initial_states_nonempty"]
            is r["ctl_initial_states_nonempty"]
            is r["answers_only"]
            is True
            and r["status"] == "completed-with-unknown-coverage"
            and not r["witnesses"],
            "confirmation",
        )
        return [
            k,
            "ok",
            bits(meta, r, n_senders),
            sha(model),
            sha(mapping),
            obs["log"],
            sha((d / "raw.log").read_bytes()),
            len(r["properties"]),
            obs["elapsed_ms"],
            obs["rss_bytes"],
        ]


def independent(d):
    from forecast464 import snapshot
    from orders465 import forecast

    allrows = panel("full")
    registered = snapshot()
    result = {}
    d.mkdir()
    with ProcessPoolExecutor(5) as pool:
        for j in range(0, len(allrows), 200):
            group = allrows[j : j + 200]
            for a, x in zip(
                group, pool.map(forecast, (inputs(*a) for a in group)), strict=True
            ):
                result[key(*a)] = x
    payload = encode(result)
    (d / "all.json.gz").write_bytes(gzip.compress(payload, mtime=0))
    different = [k for k in registered if registered[k] != result[k]]
    print(len(result), sha(payload), len(different), different[:3], flush=True)
    require(not different, "forecasts")


def audit(g, folder, jobs, elapsed):
    from forecast464 import snapshot

    expected = snapshot()
    h = sha256()
    old = sha256()
    fingerprint = sha256()
    totals = Counter()
    issues = []
    with gzip.open(folder / "ledger.jsonl.gz") as f:
        for line, a in zip(f, jobs, strict=True):
            row = read(line)
            k = key(*a)
            require(row[0] == k and line == encode(row), "key")
            fingerprint.update(line)
            old.update(encode([k, expected[k]]))
            if row[1] != "ok":
                totals["unknown"] += 1
                issues.append(row)
                continue
            require(
                len(row) == 10
                and len(row[2]) == 57
                and set(row[2]) <= {"0", "1"}
                and all(len(bytes.fromhex(d)) == 32 for d in row[3:7])
                and row[7] >= 99
                and min(row[8:]) > 0,
                k,
            )
            h.update(encode([k, row[2]]))
            totals.update(rows=1, answers=row[7], compared=57)
            if row[2] != expected[k]:
                totals["different"] += 1
                issues.append([k, expected[k], row[2]])
    require(old.hexdigest() == read(META.read_bytes())["sha256"][g], "prior")
    out = {
        "tools": TOOLS,
        "registration": REG,
        "elapsed": elapsed,
        "counts": dict(totals),
        "stage": g,
        "actual": h.hexdigest(),
        "ledger": fingerprint.hexdigest(),
        "issues": issues,
    }
    print(g, totals, elapsed, issues[:2], flush=True)
    return out


def measure(work, b, g, again):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        pilot = read((work / "pilot/report.json").read_bytes())
        require(
            not pilot["issues"]
            and pilot["tools"] == TOOLS
            and pilot["actual"] == read(META.read_bytes())["sha256"]["pilot"],
            "pilot",
        )
    jobs = panel(g)
    folder = work / g
    info = folder / "report.json"
    if not again:
        folder.mkdir()
        start = time.monotonic()
        with (
            (folder / "ledger.jsonl.gz").open("xb") as dst,
            gzip.GzipFile(fileobj=dst, mode="wb", mtime=0, compresslevel=1) as stream,
            ProcessPoolExecutor(12) as pool,
        ):
            for i in range(0, len(jobs), 256):
                batch = jobs[i : i + 256]
                for result in pool.map(one, [(folder, b, spec) for spec in batch]):
                    stream.write(encode(result))
                if i % 4096 == 0:
                    print(
                        i + len(batch), round(time.monotonic() - start, 1), flush=True
                    )
        sec = round(time.monotonic() - start, 3)
    else:
        sec = read(info.read_bytes())["elapsed"]
    out = audit(g, folder, jobs, sec)
    if not again:
        dump(info, out)
    require(read(info.read_bytes()) == out and tools() == TOOLS, "audit")


if __name__ == "__main__":
    if sys.argv[1] == "independent":
        independent(Path(sys.argv[2]))
    else:
        work, b, g, *opts = sys.argv[1:]
        require(g in ("pilot", "rest") and opts in ([], ["--audit"]), "flags")
        measure(Path(work), Path(b).resolve(), g, bool(opts))
