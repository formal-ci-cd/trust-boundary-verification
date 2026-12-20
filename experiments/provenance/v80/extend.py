"""Re-run incomplete length trials, preserving both measurements."""

import sys, argparse, json, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from scale import verify, validate, freeze, digest, read, emit, require, METHODS


def label(folder):
    # verify prints a structured status, then an error line on inconclusive results.
    text = (folder / "answer.json").read_text()
    rec = read(folder / "record.json")
    require(digest(folder / "answer.json") == rec["log"], "raw")
    if rec["timeout"]:
        return "wrapper-timeout"
    try:
        payload, stop = json.JSONDecoder().raw_decode(text)
    except ValueError:
        return "no-report"
    if text[stop:].strip() and not rec["exit"]:
        return "extra-output"
    return payload["status"]


def run(a):
    d = a.root
    b = a.binary.resolve()
    validate(b)
    pairs = freeze(d)
    compiled = read(d / "models.json")
    tasks = []
    for k, (r, _) in pairs.items():
        if not a.lower <= r["n"] <= a.upper:
            continue
        for kind in a.methods:
            folder = d / "main" / kind / k
            require((folder / "record.json").is_file(), "not finished")
            if label(folder) not in ("timeout", "inconclusive"):
                continue
            if kind == "sat" and label(folder) == "inconclusive":
                continue
            tasks.append((kind, k))
    out = d / a.name
    if not a.audit:
        out.mkdir()
    opts = dict(
        lower=a.lower,
        upper=a.upper,
        methods=a.methods,
        timeout=a.timeout,
        candidates=[list(t) for t in tasks],
        workers=a.workers,
    )
    emit(out / "plan.json", opts)

    def check(task):
        kind, k = task
        r = pairs[k][0]
        path = d / "models" / k / "pair.smv"
        require(
            digest(path) == compiled[k]["model"]
            and digest(path.with_suffix(".smv.map.json")) == compiled[k]["mapping"],
            "model",
        )
        extra = out / kind / k
        if a.audit and not (extra / "record.json").exists():
            return None
        if not a.audit and a.until and time.time() + a.timeout + 45 > a.until:
            return None
        row = verify(
            b,
            path,
            extra,
            "sat" if kind == "deep" else kind,
            a.timeout,
            a.audit,
            max(40, 16 + r["n"]) if kind == "deep" else 32,
        )
        row["reason"] = label(extra)
        require(row["answer"] in ("unknown", r["expected"]), "inconsistent " + k)
        return row

    print("start", a.name, len(tasks), flush=True)
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        futures = {pool.submit(check, t): "/".join(t) for t in tasks}
        for i, f in enumerate(as_completed(futures), 1):
            key = futures[f]
            r = f.result()
            rows[key] = r
            print(
                time.strftime("%H:%M:%S"),
                i,
                key,
                r["reason"] if r else "deferred",
                flush=True,
            )
    emit(out / "rows.json", rows)
    print(
        Counter(
            (k.split("/")[0], v["answer"] if v else "deferred") for k, v in rows.items()
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("name")
    p.add_argument("--lower", type=int, required=True)
    p.add_argument("--upper", type=int, required=True)
    p.add_argument("--methods", nargs="+", choices=METHODS, required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--timeout", type=int, required=True)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--until", type=int)
    run(p.parse_args())
