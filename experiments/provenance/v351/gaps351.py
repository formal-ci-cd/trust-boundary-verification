"""Aggregated, read-only structural diagnostics for the existing locked sample."""

import re
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v321"))
from structure import check, read, write


def describe(previous, latest):
    r, s = [read(p / "results.json") for p in (previous, latest)]
    check(r.keys() == s.keys() and len(s) == 1000, "root inventory")
    reasons = Counter()
    features = Counter()
    for k in r:
        u, v = [t[k]["plain"] for t in (r, s)]
        if u["status"] != "flat":
            continue
        d = latest / k / "plain"
        if v["status"] == "rejected":
            log = (d / "compile.log").read_text()
            reason = next(
                (
                    q
                    for q in (
                        "unsupported-job-failure-policy",
                        "unsupported-step-scheduling",
                    )
                    if q in log
                ),
                "other",
            )
            reasons[reason] += 1
            if reason != "unsupported-job-failure-policy":
                continue
            # This is a lexical indicator only. It includes step lines and supplied definitions.
            tags = set()
            for suffix in ("*.yml", "*.yaml"):
                for f in d.rglob(suffix):
                    for line in f.read_bytes().decode(errors="replace").splitlines():
                        if re.match(r"^\s*continue-on-error\s*:", line) and "$" in line:
                            contexts = re.findall(
                                r"\b(matrix|env|inputs|vars|github|needs|runner|strategy)\.",
                                line,
                            )
                            ops = re.findall(
                                r"==|!=|&&|\|\||\b(?:fromJSON|contains)\b", line
                            )
                            tags.add(" ".join(sorted(set(contexts + ops))))
            features[" / ".join(sorted(tags)) or "other"] += 1
        elif v["status"] == "flat" and u["model"] != v["model"]:
            ir = read(d / "model.smv.map.json")["ir"]
            reasons[
                "changed-with-job-tolerance"
                if any(j.get("continue_on_error") for j in ir["jobs"])
                else "changed-other"
            ] += 1
    return {"reasons": dict(reasons), "tokens": dict(features)}


def verify(rows, ref):
    check(ref["previous"] == read(V / "v321/shell.json")["current"], "start")
    check(ref["current"] == read(V / "v350/results.json")["bin"], "build")
    check(
        rows["reasons"]
        == {"changed-with-job-tolerance": 7, "unsupported-job-failure-policy": 5},
        "categories",
    )
    check(
        sum(rows["tokens"].values()) == 5
        and ref["details"]["arm-plain"]
        == {"flat-flat": 966, "flat-rejected": 5, "rejected-rejected": 29},
        "loss",
    )
    check(
        ref["details"]["after-artifact"]["complete"] == 219
        and ref["delta"] == {"model-changed-plain": 7, "changed_arm": 0},
        "identity",
    )
    print(rows)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify(read(V / "v351/gaps.json"), read(V / "v351/interim.json"))
    else:
        old, new, dest = [Path(t) for t in sys.argv[1:4]]
        data = describe(old, new)
        if "--audit" not in sys.argv:
            write(dest, data)
        check(read(dest) == data, "archive")
        print(data)
