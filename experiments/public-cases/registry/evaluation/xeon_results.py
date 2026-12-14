"""Recheck the frozen 12-hour run and emit its per-input CSV. No solver is launched."""
import csv
import json
from pathlib import Path
import re
import sys

from validate_xeon import load, sha, verify
from xeon import FLAGS, script, size, summarize


def collect(root):
    prior = load(Path(__file__).with_name("results.json"))
    expected = {a["id"] for a in prior["rows"]}
    rows = {}
    for slot in ("slot0", "slot1"):
        work = root / "wide/long" / slot / "work"
        plan = load(work / "plan.json")
        verify(not load(work / "end.json")["errors"], slot)
        verify(plan["packet"] == prior["packet"] and plan["limit"] == 43200, slot)
        for k, name in (("runner", "xeon.py"), ("launcher", "fanout.py")):
            verify(plan[k] == sha(Path(__file__).with_name(name)), name)
        for key in plan["keys"]:
            d = work / key
            a = load(d / "run.json")
            trial = load(root / "short" / slot / "work" / key / "run.json")
            verify(key not in rows and a["id"] == key and a["limit"] == 43200, key)
            verify(a["compile"]["rc"] == 0 and not a["compile"]["timeout"], key)
            for field in ("model", "inputs", "options", "request_sha"):
                verify(a[field] == trial[field], (key, field))
            for field, name in (("model", "model.smv"), ("request_sha", "request.txt"), ("log_sha", "nusmv.log")):
                verify(a[field] == sha(d / name), (key, name))
            keys = [] if key.endswith("-frozen") else list(FLAGS) + list(a["sites"])
            verify((d / "request.txt").read_text() == script(keys), key)
            log = (d / "nusmv.log").read_text()
            s = a["solver"]
            timeout = s["timeout"]
            verify((s["rc"] == -9 and s["wall_s"] >= a["limit"]) if timeout else s["rc"] == 0, key)
            result = summarize(log, keys, "timeout" if timeout else None)
            for field, value in {**size(d / "model.smv"), **result}.items():
                verify(a[field] == value, (key, field))
            verify(result["verification"] == ("timeout" if timeout else "answered" if keys else "fsm-only"), key)
            specs = re.findall(r"-- specification AG !(\w+)\s+is (true|false)", log)
            verify(specs == [(k, "false" if a["answers"][k] else "true") for k in ([] if timeout else keys)], key)
            verify(not timeout or ("answers" not in a and "LEFT_" not in log), key)
            samples = [json.loads(x) for x in (d / "telemetry.jsonl").read_text().splitlines()]
            samples = [x for x in samples if x["phase"] == "nusmv"]
            peak = max(x["sampled_peak_kib"] or 0 for x in samples)
            verify(peak <= s["sampled_peak_kib"], key)
            last = samples[-1]
            answers = a.get("answers", {})
            rows[key] = dict(
                id=key, reused=key in plan["reused"], yaml=len(a["inputs"]), jobs=a["jobs"],
                compile_s=a["compile"]["wall_s"], verification=a["verification"], last=a["last_marker"],
                solver_s=s["wall_s"], cpu_s=round(s["user_s"] + s["system_s"], 3),
                sampled_peak_kib=s["sampled_peak_kib"], wait4_maxrss_kib=s["wait4_maxrss_kib"],
                last_sample_unix=last["unix"], last_rss_kib=last["memory_kib"].get("VmRSS", "NA"),
                log2_upper=round(a["log2_upper"], 4), reachable=a["reachable"] or "NA",
                last_bdd_nodes=(a["bdd_samples"] or ["NA"])[-1], coverage=a["coverage"],
                **{k: answers.get(k, "NA") for k in FLAGS},
                auxiliary="|".join(f"{k}={kind}:{answers.get(k, 'NA')}" for k, kind in a["sites"].items()),
                model_sha256=a["model"], request_sha256=a["request_sha"], log_sha256=a["log_sha"])
    verify(rows.keys() == expected, "unexpected input set")
    return [rows[k] for k in sorted(rows)]


if __name__ == "__main__":
    data = collect(Path(sys.argv[1]))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
