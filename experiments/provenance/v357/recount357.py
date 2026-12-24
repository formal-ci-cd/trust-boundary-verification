"""Build or verify address-independent graphs and their counts without extracting files."""

import gzip
import json
import sys
from decimal import Decimal, localcontext
from pathlib import Path

from run357 import compare, measure, need, read, sha

BASE = Path(__file__).parent
GROUPS = ("toy", "small", "medium", "baseline", "target")


def encode(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()


def check_rows(ledger, records):
    need(records.keys() == ledger.keys(), "same diagrams")
    for k, r in ledger.items():
        rec = records[k]
        need(sha(encode(rec)) == r["projection"], (k, "digest"))
        totals = measure(rec)
        need(totals.items() <= r.items(), (k, "count"))
        with localcontext() as ctx:
            ctx.prec = 6
            if r["display"] != "inf":
                need(+Decimal(totals["reachable"]) == Decimal(r["display"]), k)
        need(
            all(
                len(bytes.fromhex(r[c])) == 32
                for c in ("log", "model", "order", "script")
            ),
            "metadata",
        )


def count_all(summary, records):
    need(set(summary) == set(GROUPS), "groups")
    ledger = {}
    for g, v in summary.items():
        compare(v, g)
        need(not ledger.keys() & v["rows"].keys(), "duplicate")
        ledger.update(v["rows"])
    check_rows(ledger, records)
    reported = {k for k, v in ledger.items() if v["display"] == "inf"}
    need(reported == {"48-chain-K", "48-chain-R"}, "reporting")
    print(
        "diagrams", len(ledger), {k: ledger[k]["reachable"] for k in sorted(reported)}
    )


def gather(dest, summary, records):
    target = dest / "graphs.json.gz"
    need(not target.exists() and not (dest / "summary.json").exists(), "new outputs")
    with target.open("xb") as f:
        f.write(gzip.compress(encode(records), mtime=0))
    with (dest / "summary.json").open("x") as f:
        json.dump(summary, f, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        count_all(
            read((BASE / "summary.json").read_bytes()),
            read(gzip.decompress((BASE / "graphs.json.gz").read_bytes())),
        )
    else:
        base = Path(sys.argv[1])
        reports = {g: read((base / g / "results.json").read_bytes()) for g in GROUPS}
        packed = {
            k: read((base / g / k / "encoded.json").read_bytes())
            for g, v in reports.items()
            for k in v["rows"]
        }
        count_all(reports, packed)
        gather(base, reports, packed)
