"""Rebuild unaffected branches, and inspect the original 256 rejected requests."""

import sys, argparse, threading, resource, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v118"))
from run import inputs, trial, check_solver, read, require, digest, emit, build


def run(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == a.pin, "build")
    table = read(a.previous / "summary.json")
    mode = a.mode
    data, plan = inputs(a.corpus, mode)
    source = a.previous / mode
    require(digest(source / "rows.json") == table[mode]["model"], "reference")
    prior = read(source / "rows.json")
    require(data.keys() == prior.keys(), "cohort")
    out = a.dest / mode
    if not a.audit:
        out.mkdir()

    def one(k):
        folder = out / k
        r = plan[k]
        f = data[k]
        require(
            all((source / k / n).read_bytes() == v for n, v in f.items()),
            "original inputs",
        )
        old = prior[k]
        if mode == "no_literal":
            raw = (source / k / "compile.log").read_text()
            require(
                old["status"] == "not_compiled" and "trace-lineage" in raw,
                "previous error",
            )
            x = trial(b, folder, f, r, a.audit)
            if "model" in x:
                require("observed-member-path" in x["diagnostics"], "source diagnostic")
                m = read(folder / "pair.smv.map.json")
                [subject] = [
                    p for p in m["members"] if p["relative_path"] == "sample.txt"
                ]
                require(
                    subject.get("source_file") and len(m["members"]) == 2,
                    "explicit observation",
                )
            return x
        m = build(b, folder, f, a.audit, [*r["opts"], "--trace-pr-placement", "stages"])
        if not isinstance(m, dict):
            return dict(status=m)
        pair = dict(
            model=digest(folder / "pair.smv"),
            mapping=digest(folder / "pair.smv.map.json"),
        )
        eq = all(
            pair[n] == old[n] == digest(source / k / file)
            for n, file in [("model", "pair.smv"), ("mapping", "pair.smv.map.json")]
        )
        return dict(status="identical" if eq else "changed", **pair)

    rows = {}
    with ThreadPoolExecutor(14) as pool:
        work = {pool.submit(one, k): k for k in plan}
        for i, f in enumerate(as_completed(work), 1):
            rows[work[f]] = f.result()
            if i % 256 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(r["status"] for r in rows.values()),
                    flush=True,
                )
    emit(out / "rows.json", rows)
    print(
        mode,
        len(rows),
        Counter(r["status"] for r in rows.values()),
        Counter(r["ctl"]["answer"] for r in rows.values() if "ctl" in r),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "corpus", "previous", "dest"):
        p.add_argument(n, type=Path)
    p.add_argument("mode", choices=("present", "literal", "no_literal", "absent"))
    p.add_argument("--pin", required=True)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
