"""A registered metamorphic test on the inert prepared workflows only."""

from pathlib import Path
import sys, threading, resource, hashlib, itertools, time, yaml, argparse, copy
from functools import lru_cache
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v131")]
from score131 import PINS, read, emit, digest, require, profile, LEVELS
from rerun131 import cases, check_solver
from run import build, trial

BUILD = "25c12031fd6440ff525fa0e52ffad45d88522d58abc3ea4133d18dedf02c7a37"


def sha(v):
    return hashlib.sha256(v).hexdigest()


@lru_cache(None)
def normal(raw):
    data = yaml.load(raw, Loader=yaml.BaseLoader)
    expected = copy.deepcopy(data)
    count = 0
    for job in expected["jobs"].values():
        for item in [job, *job["steps"]]:
            if item.get("if") == "true":
                del item["if"]
                count += 1
    text = raw.decode()
    n = text.count("    if: true\n") + text.count("      - if: true\n")
    require(n == count, "condition location")
    replacement = (
        text.replace("    if: true\n", "")
        .replace("      - if: true\n        ", "      - ")
        .encode()
    )
    new = yaml.load(replacement, Loader=yaml.BaseLoader)
    require(new == expected, "no other change")
    return replacement


def derive(root):
    s = root / "stage131"
    ref = read(V / "v131/summary.json")["present"]
    require(
        digest(s / "present.json") == PINS["present"]
        and digest(s / "present/rows.json") == ref["rows"],
        "archive",
    )
    prior = read(s / "present/rows.json")
    seen = {}
    for k, f, r in cases(root, "present"):
        if r["setting"] == "off":
            continue
        key = tuple(sorted(r["files"].items())) + tuple(r["opts"])
        if key in seen:
            continue
        seen[key] = True
        inputs = {n: normal(v) if n.endswith(".yml") else v for n, v in f.items()}
        row = prior[k]
        yield (
            k,
            inputs,
            dict(
                files={n: sha(v) for n, v in inputs.items()},
                opts=r["opts"],
                before=r["files"],
                expected=row["full"],
                original=row["model"],
                prior_map=row["mapping"],
            ),
        )


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == BUILD, "binary")
    material = {k: (f, t) for k, f, t in derive(a.source)}
    plan = {k: t for k, (f, t) in material.items()}
    d = a.out
    table = d / "plan.json"
    require(len(plan) == 6688, "observations")
    if a.freeze:
        emit(table, plan)
        print(len(plan), digest(table))
        return
    require(plan == read(table) and digest(table) == a.pin, "frozen")
    keys = list(plan)
    if a.small:
        keys = keys[::151]
    folder = d / ("pilot" if a.small else "full")
    if not a.audit:
        folder.mkdir()

    def run(k):
        f, t = material[k]
        path = folder / k
        m = build(b, path, f, a.audit, t["opts"] + ["--trace-pr-placement", "stages"])
        if not isinstance(m, dict):
            return dict(status="rejected")
        h = digest(path / "pair.smv")
        g = digest(path / "pair.smv.map.json")
        out = dict(model=h, unchanged_map=g == t["prior_map"], mapping=g)
        if h == t["original"]:
            return dict(**out, status="same_model", result=t["expected"])
        test = trial(b, path / "checked", f, t, a.audit)
        require(test.get("model") == h and test.get("mapping") == g, "repeated")
        return dict(**out, status=test["status"], result=test.get("full"), checked=test)

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(run, k): k for k in keys}
        for i, j in enumerate(as_completed(jobs), 1):
            rows[jobs[j]] = j.result()
            if i % 512 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(v["status"] for v in rows.values()),
                    flush=True,
                )
    emit(folder / "rows.json", rows)
    print(Counter(v["status"] for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "source", "out"):
        p.add_argument(n, type=Path)
    for n in ("freeze", "audit", "small"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--workers", type=int, default=14)
    p.add_argument("--pin")
    main(p.parse_args())
