"""Validate a completed, paired XEON run with Python stdlib. Never infer safety from missing data."""
import hashlib
import json
from pathlib import Path
import sys


def load(p):
    return json.loads(p.read_text())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(test, why):
    if not test:
        raise ValueError(why)


def main(run):
    prior = load(Path(__file__).with_name("results.json"))
    ids = {r["id"]: r for r in prior["rows"]}
    seen = {}
    for worker in (0, 1):
        d = run / f"slot{worker}/work"
        plan = load(d / "plan.json")
        verify(not load(d / "end.json")["errors"], "worker error")
        verify(plan["packet"] == prior["packet"] and plan["limit"] == (8 if run.name == "short" else 43200), d)
        verify(plan["binary"] == sha(Path("build/workflow-smv")), "compiler")
        verify(plan["solver"] == sha(Path("NuSMV-2.7.0-linux64/bin/NuSMV")), "solver")
        verify(plan["runner"] == sha(Path(__file__).with_name("xeon.py")), "script")
        for k in plan["keys"]:
            p = d / k
            a = load(p / "run.json")
            verify(k not in seen and a["id"] == k and a["limit"] == plan["limit"], k)
            verify(a["verification"] in {"answered", "fsm-only", "timeout"}, k)
            verify(a["verification"] == "timeout" or (a["verification"] == "fsm-only") == k.endswith("-frozen"), k)
            verify(a["model"] == sha(p / "model.smv") and a["log_sha"] == sha(p / "nusmv.log")
                   and a["request_sha"] == sha(p / "request.txt"), k)
            verify(len(a["inputs"]) == ids[k]["files"] and a["jobs"] == ids[k]["jobs"], k)
            verify(a["solver"]["wait4_maxrss_kib"] > 0 and a["log2_upper"] >= 0, k)
            if a["solver"]["wall_s"] >= 1:
                verify((a["solver"]["sampled_peak_kib"] or 0) > 0, k)
            if a["verification"] == "timeout":
                verify("answers" not in a and a["solver"]["timeout"], k)
            if run.name == "long":
                short = load(Path("short") / f"slot{worker}/work" / k / "run.json")
                verify(all(short[q] == a[q] for q in ("model", "inputs", "options", "request_sha")), k)
                if "answers" in short and "answers" in a:
                    verify(short["answers"] == a["answers"], k)
            seen[k] = a
            print(k, a["verification"], a["solver"]["wall_s"], a["solver"]["sampled_peak_kib"], a["reachable"])
    verify(seen.keys() == ids.keys(), "wrong set")
    verify(sum(a["verification"] == "answered" for a in seen.values()) >= 2, "no positive process controls")
    for key in ("spire-before", "spire-after"):
        a = seen[key]
        verify(a["members"] == 1 and a["verification"] == "answered", key)
        verify(set(a["sites"].values()) == {"candidate-data-read", "candidate-module-read"}, key)
    print("checked", len(seen))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
