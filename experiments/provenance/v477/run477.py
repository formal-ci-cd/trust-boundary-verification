"""Time the full set of questions on larger versions of the original harmless reports."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v459", "v476", "v408")]
import primary408 as base
import scale459 as full
import scale476 as design
from primary408 import dump, read, require, sha


def registration():
    raw = (design.D / "expected.json").read_bytes()
    require(read(raw) == design.verify(), "registered inputs")
    return sha(raw)


def keys(g):
    return {k: y for k, stage, y, _ in design.selected() if stage == g}


def one(d, b, k, y, audit):
    bare = d / "baseline" / k
    prior = base.prepare(bare, b, y, k, audit)
    row = full.case(d / "exact" / k, b, k, y, d, ("baseline", prior), audit)
    require(row["prior"] == prior["model"], (k, "prior"))
    top = d / "exact" / k
    log = (top / "solver.log").read_bytes()
    m = read((top / "pair.smv.map.json").read_bytes())
    row.update(
        expected_order=prior["order"],
        state_variables=sum(v["kind"] != "IVAR" for v in m["variables"].values()),
        model_bytes=(top / "pair.smv").stat().st_size,
        planned=len(m["properties"]),
        deadlock_check_reported=b"No deadlock state exists" in log,
    )
    return row


def check(doc, g):
    subset = keys(g)
    require(
        doc["inputs"] == registration()
        and doc["tools"] == full.PINS
        and doc["rows"].keys() == subset.keys(),
        "bindings",
    )
    forecast = design.forecast()
    totals = Counter()
    for k, row in doc["rows"].items():
        require(
            row["model_bytes"] > 0
            and row["state_variables"] > 0
            and row["planned"] >= 128
            and row["elapsed_ms"] > 0
            and row["rss_bytes"] > 0
            and all(
                len(bytes.fromhex(row[n])) == 32
                for n in (
                    "prior",
                    "model",
                    "mapping",
                    "log",
                    "solver",
                    "expected_order",
                )
            ),
            "source",
        )
        if "unknown" in row:
            require("answers" not in row and (row["exit"] or row["timeout"]), "failed")
            totals[row["unknown"]] += 1
            continue
        require(
            not row["exit"]
            and not row["timeout"]
            and row["sets"] == forecast[k]
            and row["order"] == row["expected_order"]
            and row["deadlock_check_reported"]
            and len(row["answers"]) == row["planned"]
            and all(row["answers"][n] is True for n in base.PROPS),
            k,
        )
        totals.update(settings=1, answers=row["planned"], sets=8)
    print(g, totals, flush=True)
    return totals


def measure(root, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(g in design.GROUPS and tools() == full.PINS, "versions")
    pin = registration()
    if g == "rest":
        require(
            check(read((root / "pilot/report.json").read_bytes()), "pilot")["settings"]
            == 2,
            "pilot",
        )
    d = root / g
    if not audit:
        d.mkdir()
        for n in ("baseline", "exact", "records"):
            (d / n).mkdir()
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        queue = {pool.submit(one, d, b, k, y, audit): k for k, y in keys(g).items()}
        for task in as_completed(queue):
            k = queue[task]
            r = rows[k] = task.result()
            record = d / "records" / f"{k}.json"
            if not audit:
                dump(record, r)
            require(read(record.read_bytes()) == r, "record")
            print(
                k, r.get("unknown", "ok"), r["elapsed_ms"], r["rss_bytes"], flush=True
            )
    payload = {"tools": tools(), "inputs": pin, "rows": rows}
    if not audit:
        dump(d / "report.json", payload)
    require(payload == read((d / "report.json").read_bytes()), "audit")
    check(payload, g)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        prior = {
            key: row["source"]
            for g in ("pilot", "rest")
            for key, row in read((D.parent / f"v478/{g}.json").read_bytes())[
                "rows"
            ].items()
        }
        for g in design.GROUPS:
            report = read((D / f"{g}.json").read_bytes())
            check(report, g)
            for k, row in report["rows"].items():
                ref = prior.pop(k)
                require(
                    ref["order"] == row["expected_order"]
                    and ref["model"] == row["prior"]
                    and row["deadlock_check_reported"],
                    k,
                )
        require(
            set(prior) == {"10-wide-K-write"}, "only the separate small control remains"
        )
    else:
        root, b, g, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "flags")
        measure(Path(root), Path(b).resolve(), g, bool(opts))
