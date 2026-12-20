"""Run only the primary property on the frozen four-job stage models."""

import sys, argparse, resource, time, threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v102"))
from longstages import check_solver, require, digest, read, emit
from joint import safety


def main(a):
    check_solver()
    # The container's 128 MiB default stack is for the solver subprocess.
    # Keep coordinator threads within the address-space cap at 24 workers.
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    s = a.source
    b = a.binary.resolve()
    require(
        digest(b) == "22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962"
        and digest(s / "models/rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "pinned",
    )
    models = read(s / "models/rows.json")
    out = a.root / a.method
    if not a.audit:
        out.mkdir(parents=True)

    def trial(k):
        m = s / "models" / k / "pair.smv"
        j = m.with_suffix(".smv.map.json")
        require(
            models[k] == dict(model=digest(m), mapping=digest(j))
            and read(j)["primary_property"] == "no_pr_placement",
            "identical",
        )
        return safety(
            b,
            m,
            out / k,
            a.method,
            "pr_placement",
            1200 if a.method == "bdd" else 240,
            a.audit,
            12,
        )

    rows = {}
    keys = sorted(models, key=lambda k: -(s / "models" / k / "pair.smv").stat().st_size)
    with ThreadPoolExecutor(24 if a.method == "bdd" else 8) as pool:
        jobs = {pool.submit(trial, k): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            rows[jobs[f]] = f.result()
            if i % 8 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(v["answer"] for v in rows.values()),
                    flush=True,
                )
    emit(out / "rows.json", rows)
    print(Counter((v["reason"], v["answer"]) for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("method", choices=["bdd", "sat"])
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
