"""Verify sealed pilot and remainder against historic model hashes and all observed outcome profiles."""

import gzip
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v461"))
from forecast461 import generate, plan, register
from large463 import TOOLS, need, read, template


def pack(root):
    for g in ("pilot", "rest"):
        src = root / g
        report = read((src / "report.json").read_bytes())
        h = sha256()
        max_time = peak = 0
        seen = set()
        outputs = []
        with gzip.open(src / "ledger.jsonl.gz") as f:
            for line in f:
                h.update(line)
                i, _, old, bits, model, _, _, _, n, elapsed, memory = read(line)
                need(len(old) == 20 and n >= 32 and model not in seen, "model or count")
                seen.add(model)
                outputs.append([i, bits])
                max_time = max(max_time, elapsed)
                peak = max(peak, memory)
        need(
            h.hexdigest() == report["ledger"]
            and len(outputs) == report["counts"]["rows"],
            "ledger",
        )
        payload = {
            "report": report,
            "max_verify_ms": max_time,
            "max_rss": peak,
            "answers": outputs,
        }
        with (D / f"{g}.json.gz").open("xb") as out:
            out.write(gzip.compress(template.encode(payload), mtime=0))


def check():
    expected = generate()
    certificate = read((D.parent / "v461/registered.json").read_bytes())
    need(register(expected) == certificate, "forecast")
    chosen = set(plan()["pilot"])
    measured = {}
    totals = Counter()
    for g in ("pilot", "rest"):
        payload = read(gzip.decompress((D / f"{g}.json.gz").read_bytes()))
        report = payload["report"]
        record = read((D.parent / f"v425/{g}.json").read_bytes())
        need(
            report["tools"] == TOOLS
            and report["stage"] == g
            and report["old"] == record["comparison"]["sha"]
            and report["exact"] == certificate[g]["sha"]
            and len(bytes.fromhex(report["ledger"])) == 32,
            "report",
        )
        need(
            payload["max_verify_ms"] > 0
            and payload["max_rss"] > 0
            and report["elapsed"] > 0,
            "resources",
        )
        jobs = [i for i in sorted(expected) if (i in chosen) == (g == "pilot")]
        need(report["counts"]["rows"] == len(jobs), "scope")
        for (i, bits), idx in zip(payload["answers"], jobs, strict=True):
            need(i == idx and i not in measured and expected[i][1] == bits, "bits")
            measured[i] = (expected[i][0], bits)
        totals.update(report["counts"])
    need(register(measured) == certificate and len(measured) == 81750, "all")
    print(totals, certificate["all"]["counts"])


if __name__ == "__main__":
    if len(sys.argv) == 2:
        pack(Path(sys.argv[1]))
    check()
