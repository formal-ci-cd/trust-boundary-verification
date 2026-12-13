"""Resume a pinned two-slot evaluation with all remaining inputs running at once."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import shutil
import time

import xeon
from xeon import SMV, one, packet, PIN, read, save, sha
from validate_xeon import verify

LIMIT = 43200


def inspect(previous, short, compiler, files):
    plans, reused, jobs = {}, {}, {}
    for w in ("slot0", "slot1"):
        prior = previous / w / "work"
        plan = read(prior / "plan.json")
        for key, value in dict(packet=PIN, binary=sha(compiler), solver=sha(SMV),
                               runner=sha(Path(xeon.__file__)), limit=LIMIT).items():
            verify(plan[key] == value, (w, key))
        plans[w] = plan
        for k in plan["keys"]:
            verify(k in files and k not in reused and k not in jobs, k)
            d = prior / k
            ref = read(short / w / "work" / k / "run.json")
            verify(ref["id"] == k and ref["inputs"] == [sha(f) for f in files[k]], k)
            if not (d / "run.json").exists():
                jobs[k] = (w, ref)
                continue
            a = read(d / "run.json")
            verify(a["id"] == k and a["limit"] == LIMIT and a["verification"] in
                   ("answered", "fsm-only", "timeout"), k)
            verify(a["model"] == sha(d / "model.smv") and a["log_sha"] == sha(d / "nusmv.log")
                   and a["request_sha"] == sha(d / "request.txt"), k)
            verify(all(a[x] == ref[x] for x in ("model", "inputs", "options", "request_sha")), k)
            reused[k] = w
    verify(set(reused) | set(jobs) == set(files), "incomplete packet")
    return plans, reused, jobs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preflight", action="store_true")
    args = ap.parse_args()
    compiler = Path("/build/workflow-smv")
    previous, short, out = Path("/previous"), Path("/short"), Path("/output/long")
    files = packet(Path("/packet"))
    plans, reused, jobs = inspect(previous, short, compiler, files)
    print("reused", sorted(reused), "remaining", sorted(jobs), flush=True)
    if args.preflight:
        return
    out.mkdir()
    for w, plan in plans.items():
        dest = out / w / "work"
        dest.mkdir(parents=True)
        for k in plan["keys"]:
            if k in reused:
                shutil.copytree(previous / w / "work" / k, dest / k)
        save(dest / "plan.json", dict(plan, fanout_start=time.time(), launcher=sha(Path(__file__)),
                                     reused=[k for k in plan["keys"] if k in reused]))

    def measure(key):
        w, ref = jobs[key]
        path = out / w / "work" / key
        print(time.ctime(), "start", key, flush=True)
        try:
            row = one(key, files[key], compiler, path, LIMIT)
            verify(all(row[x] == ref[x] for x in ("model", "inputs", "options", "request_sha")), key)
        except Exception as e:
            row = dict(id=key, verification="worker-error", detail=repr(e))
        save(path / "run.json", row)
        print(time.ctime(), key, row["verification"], flush=True)
        return row

    results = {}
    if jobs:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            results = {r["id"]: r for r in pool.map(measure, jobs)}
    failed = [k for k, r in results.items() if r["verification"] not in ("answered", "fsm-only", "timeout")]
    for w, plan in plans.items():
        save(out / w / "work/end.json", dict(errors=[k for k in failed if k in plan["keys"]], ended=time.time()))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
