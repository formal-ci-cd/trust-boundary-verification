"""Compare unchanged synthetic models at 10..48 producer jobs, including all exact outcome queries."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v408", "v457")]
from primary408 import (
    TOOLS as OLD,
)
from primary408 import (
    dump,
    frozen,
    read,
    registration,
    require,
    run,
    run_process,
    selected,
    sha,
)

PINS = [(D.parent / "v456/compiler.sha256").read_text().strip(), OLD[1]]
PHASES = ("pilot", "middle", "large")


def stage(k):
    n = int(k.split("-")[0])
    return "pilot" if n == 10 else "middle" if n <= 31 else "large"


def previous():
    out = {}
    pin = sha(frozen(registration()))
    for g in PHASES:
        raw = read((D.parent / f"v416/{g}.json").read_bytes())
        require(raw["registration"] == pin, "samples")
        for k, r in raw["rows"].items():
            require(k not in out and "unknown" not in r, "old")
            out[k] = (g, r)
    require(len(out) == 40, "old size")
    return out


def sets(row):
    points = {}
    for phase in ("saved", "sent"):
        data = row[phase]
        bit = ["0"] * 8
        if data["reachable"]:
            family = data["from_entry"]["exact_endings"]
            require(family and data["both_from_same_initial"] is False, "initial")
            for ends in family:
                num = sum(1 << ("gain", "plain", "missing").index(n) for n in ends)
                require(bit[num] == "0" and len(set(ends)) == len(ends), "repeated set")
                bit[num] = "1"
        else:
            require(
                data["from_entry"] is None and "both_from_same_initial" not in data,
                "absent",
            )
        points[phase] = "".join(bit)
    return points


def case(d, b, key, y, archive, old, audit):
    group, r = old
    ref = (archive / group / key / "pair.smv").read_bytes()
    require(sha(ref) == r["model"], "prior model")
    args = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--no-job-limit",
        "--compare-initial-outcomes",
        "--exact-receipt-outcomes",
        "--output",
        "pair.smv",
    ]
    if not audit:
        d.mkdir()
        for n, blob in y.items():
            (d / n).write_bytes(blob)
        dump(d / "build.json", run(args, d, "build"))
    build = read((d / "build.json").read_bytes())
    require(
        build["cmd"] == args
        and build["code"] == 0
        and all((d / n).read_bytes() == s for n, s in y.items()),
        key,
    )
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    stripped = b"".join(
        s
        for s in raw.splitlines(keepends=True)
        if not s.startswith((b"  delivery_", b"CTLSPEC NAME no_delivery_"))
    )
    require(stripped == ref, (key, "transition or prior formula mismatch"))
    require(
        len(m["ir"]["jobs"]) == int(key.split("-")[0]) + 1
        and len(m["object_receipts"]) == 4
        and sum(n.startswith("no_delivery_") for n in m["properties"]) == 128
        and [o["name"] for o in m["objects"][:4]] == ["sample"] * 4,
        "scope",
    )
    cmd = [
        str(b),
        "verify",
        "pair.smv",
        "--answers-only",
        "--job-order",
        "--monolithic",
        "--large-bdd-tables",
        "--timeout",
        "43200",
        "--log",
        "solver.log",
    ]
    f = d / "result.log"
    if not audit:
        dump(d / "clock.json", {"cmd": cmd, **run_process(cmd, d, f, limit=43320)})
    rec = read((d / "clock.json").read_bytes())
    require(rec.pop("cmd") == cmd and rec["log"] == sha(f.read_bytes()), key)
    log = (d / "solver.log").read_bytes()
    rec.update(
        build_ms=build["ms"],
        solver=sha(log),
        prior=sha(stripped),
        model=sha(raw),
        mapping=sha(meta),
    )
    if rec["timeout"] or rec["exit"]:
        rec["unknown"] = (
            "timeout"
            if rec["timeout"] or b'"status": "timeout"' in f.read_bytes()
            else "exit"
        )
        return rec
    data = read(f.read_bytes())
    require(
        data["status"] == "completed-with-unknown-coverage"
        and data["initial_states_nonempty"]
        is data["ctl_initial_states_nonempty"]
        is True
        and data["answers_only"] is True
        and not data["witnesses"]
        and "selected_properties" not in data,
        "domain",
    )
    require(
        b"No deadlock state exists" in log
        and b" -mono -dcx -source " in log
        and log.count(b"TBV_BDD_CHECKS_FINISHED") == 1,
        "execution",
    )
    [fingerprint] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", log)
    require(fingerprint.decode() == r["order"], (key, "order"))
    rec["order"] = fingerprint.decode()
    results = {a["expression"]: a["value"] for a in data["properties"]}
    require(
        len(results) == len(data["properties"]) == len(m["properties"])
        and all(type(v) is bool for v in results.values()),
        "results",
    )
    rec["answers"] = {k: not results[v] for k, v in m["properties"].items()}
    rec["sets"] = [sets(data["deliveries"][f"object_{i}"]) for i in range(4)]
    return rec


def forecast():
    import design457

    raw = (design457.D / "expected.json").read_bytes()
    require(
        sha(raw) == "b5d517e5d1d89b1bc98d9d5884f3915b08a2f71ba06e854d1677113dafc09a5f",
        "forecast",
    )
    require(
        read(raw)
        == {"exact": design457.snapshot(), "initial": design457.initial_snapshot()},
        "forecast record",
    )
    return read(raw)["exact"]


def check(g, doc):
    prior = previous()
    keys = {k for k in prior if stage(k) == g}
    expect = forecast()
    require(
        doc["tools"] == PINS
        and doc["rows"].keys() == keys
        and expect.keys() == prior.keys(),
        "scope",
    )
    totals = Counter()
    for k, row in doc["rows"].items():
        _, old = prior[k]
        require(
            row["prior"] == old["model"]
            and all(
                len(bytes.fromhex(row[h])) == 32
                for h in ("model", "mapping", "solver", "log")
            )
            and row["elapsed_ms"] > 0
            and row["rss_bytes"] > 0,
            k,
        )
        if "unknown" in row:
            require(row["timeout"] or row["exit"], "unknown")
            totals["unknown"] += 1
            continue
        require(
            not row["exit"]
            and not row["timeout"]
            and row["order"] == old["order"]
            and row["sets"] == expect[k]
            and all(row["answers"][n] == v for n, v in old["answers"].items()),
            (k, row["sets"], expect[k]),
        )
        require(
            sum(n.startswith("no_delivery_") for n in row["answers"]) == 128, "coverage"
        )
        totals.update(settings=1, answers=len(row["answers"]), sets=8)
    print(g, totals, flush=True)
    return totals


def main(work, b, archive, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS, "tools")
    for prev in PHASES[: PHASES.index(g)]:
        require(
            not check(prev, read((work / prev / "results.json").read_bytes()))[
                "unknown"
            ],
            "prior",
        )
    root = work / g
    if not audit:
        root.mkdir()
    forecast()
    targets = {k: y for k, _, y, _ in selected() if stage(k) == g}
    logs = previous()
    rows = {}
    with ThreadPoolExecutor(8) as pool:
        queued = {
            pool.submit(case, root / k, b, k, targets[k], archive, logs[k], audit): k
            for k in sorted(
                targets, key=lambda k: ("wide" not in k, -int(k.split("-")[0]), k)
            )
        }
        for f in as_completed(queued):
            k = queued[f]
            row = rows[k] = f.result()
            print(
                k,
                row.get("unknown", "ok"),
                row["elapsed_ms"],
                row["rss_bytes"],
                flush=True,
            )
    doc = {"tools": tools(), "rows": rows}
    if not audit:
        dump(root / "results.json", doc)
    require(read((root / "results.json").read_bytes()) == doc, "replay")
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (check(g, read((D / f"{g}.json").read_bytes())) for g in PHASES),
                Counter(),
            )
        )
    else:
        work, b, archive, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        main(Path(work), Path(b).resolve(), Path(archive), g, bool(flags))
