"""AB/BA timing repeats. Supply only the fixed v87 archive."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from collections import Counter
import sys, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v87"))
from study87 import (
    verify,
    validate,
    digest,
    read,
    require,
    emit,
    cases,
    bounded,
    label,
    sha,
)

PIN = "548b68d1d46ebf58c0caf4ab2b54176c3161d839019fab57a85f9c827d9962ef"


def main(a):
    b = a.binary.resolve()
    validate(b)
    s = a.source
    plan = read(s / "plan.json")
    require(
        digest(s / "plan.json") == PIN and {k: x for k, f, x in cases()} == plan,
        "input pin",
    )
    labels = read(s / "summary.json")["hashes"]
    original = {}
    for name, pin in labels.items():
        file = s / name / "rows.json"
        require(digest(file) == pin, "base")
        original[name] = read(file)
    d = a.root / ("pilot" if a.pilot else "main")
    if not a.audit:
        d.mkdir()
    keys = sorted(
        (key for key, r in plan.items() if not a.pilot or r["n"] in (2, 7)),
        key=lambda k: sha(k.encode()),
    )
    assignment = {k: "ABBA" if i % 2 == 0 else "BAAB" for i, k in enumerate(keys)}
    emit(d / "plan.json", assignment)

    def one(k):
        root = s / "models" / k
        model = root / "pair.smv"
        mapping = root / "pair.smv.map.json"
        require(
            digest(model) == original["models"][k]["model"]
            and digest(mapping) == original["models"][k]["mapping"],
            "archive",
        )
        rows = []
        for j, method in enumerate(assignment[k]):
            out = d / k / str(j)
            before = time.monotonic()
            if not a.audit:
                out.mkdir(parents=True)
            arm = "combined" if method == "A" else "bdd"
            data = verify(
                b,
                model,
                out / "direct",
                "sat" if arm == "combined" else "bdd",
                300 if arm == "combined" else 10800,
                a.audit,
                8,
            )
            data["reason"] = label(out / "direct")
            if arm == "combined" and data["reason"] in ("timeout", "inconclusive"):
                require(data["answer"] == "unknown", "status")
                extra = bounded(model, read(mapping), out, a.audit)
                data.update(aux=extra, answer=extra["answer"])
            if not a.audit:
                emit(out / "elapsed.json", round((time.monotonic() - before) * 1000, 3))
            data.update(ms_total=read(out / "elapsed.json"), method=arm)
            require(
                data["answer"] in ("unknown", plan[k]["expect"])
                and original[arm][k]["answer"] == plan[k]["expect"],
                "contradiction",
            )
            rows.append(data)
        return rows

    keys.sort(key=lambda k: -plan[k]["n"])
    results = {}
    with ThreadPoolExecutor(12) as pool:
        jobs = {pool.submit(one, k): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            k = jobs[f]
            results[k] = f.result()
            if i % 4 == 0:
                print(
                    time.strftime("%H:%M:%S"),
                    i,
                    Counter(r["answer"] for g in results.values() for r in g),
                    flush=True,
                )
    emit(d / "rows.json", results)
    print(len(results), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ["binary", "source", "root"]:
        p.add_argument(n, type=Path)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
