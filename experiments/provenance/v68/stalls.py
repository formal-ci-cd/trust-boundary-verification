"""Read partial logs conservatively. No verdict is adopted from a timed out call."""

from collections import Counter
import argparse
import re
from pathlib import Path

from all68 import sha, read, require, write


def collect(a):
    first = read(a.first / "summary.json")
    extended = read(a.second / "summary.json")
    require(extended["prior"] == sha(a.first / "summary.json"), "source")
    merged = {**first["rows"], **extended["rows"]}
    cases = {}
    for k, r in merged.items():
        if r["status"] != "timeout":
            continue
        log = a.second / k / "solver.log"
        mapping = a.source / "steps" / k / "model.smv.map.json"
        require(sha(log) == r["solver_log"], k)
        raw = log.read_text(errors="replace").split("--- verification summary ---")[0]
        props = read(mapping)["properties"]
        outputs = Counter(
            e.strip()
            for e in re.findall(
                r"^-- specification (.+?) is (?:true|false)$", raw, re.M
            )
            if e.strip() != "FALSE"
        )
        missing = Counter(props.values()) - outputs
        require(
            len(props) == r["planned"]
            and sum(outputs.values()) == r["observed"]
            and not outputs - Counter(props.values()),
            "responses",
        )
        require(
            ("No deadlock state exists" in raw) == r["observed_totality"]
            and r["got"] == "unknown",
            "status",
        )
        cases[k] = dict(
            raw_sha=sha(log),
            mapping=sha(mapping),
            bytes=log.stat().st_size,
            planned=len(props),
            observed=sum(outputs.values()),
            totality_marker=r["observed_totality"],
            missing_when_partial=missing if outputs else None,
            peak_rss_bytes=r["rss_bytes"],
            elapsed_ms=r["elapsed_ms"],
        )
    found = dict(
        summary=sha(a.second / "summary.json"),
        planned=sum(x["planned"] for x in merged.values()),
        accepted=extended["ctl"],
        partial=sum(x["observed"] for x in cases.values()),
        timeouts=cases,
    )
    require(
        found["accepted"] + sum(x["planned"] for x in cases.values())
        == found["planned"],
        "volume",
    )
    if not a.audit:
        write(a.out, found)
    require(read(a.out) == found, "audit")
    print(len(cases), found["partial"], found["planned"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "first", "second", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    collect(p.parse_args())
