"""Frozen, offline compiler observation checks. No source code from the sample is run."""

import sys, json, hashlib, argparse, shutil, resource, re
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path

V = Path("experiments/provenance").resolve()
sys.path.insert(0, str(V / "v18"))
from cohort import digest, read, require, write
import named, recipes, assess

MODES = ["external", "static", "query", "producer"]


def emit(p, v):
    if not p.exists():
        write(p, v)
    require(read(p) == v, p.name)


def h(key):
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def either(terms):
    terms = list(terms)
    require(terms, "empty")
    while len(terms) > 1:
        terms = [
            "(" + " | ".join(terms[i : i + 8]) + ")" for i in range(0, len(terms), 8)
        ]
    return terms[0]


def questions(m):
    obj = m["object_receipts"]
    mem = m.get("member_receipts", [])

    def ident(r):
        return r["job"], r["step"], r["object"]

    index = {}
    for r in obj + mem:
        require(re.fullmatch(r"(object|member)_receipt_\d+", r["received"]), "symbol")
    for r in obj:
        index.setdefault(ident(r), []).append(r["received"])
    terms = {"initial": "TRUE", "receipt": either(r["received"] for r in obj)}
    if mem:
        terms["member"] = either(r["received"] for r in mem)
        terms["detached"] = either(
            f"({r['received']} & !{either(index[ident(r)])})" for r in mem
        )
    terms["inconsistent"] = "(transfer xor " + terms["receipt"] + ")"
    return terms


def cases(root):
    summary = read(V / "v76/oss.json")
    result = {}
    work = {}
    for mode in MODES:
        folder = root / mode
        pin = folder / "results.json"
        require(digest(pin) == summary["trials"][mode], "pin")
        run = read(pin)
        require(
            run["binary"] == summary["binary"]
            and run["solver"] == summary["solver"]
            and len(run["rows"]) == 1000,
            "version",
        )
        result[mode] = {}
        for key, arms in run["rows"].items():
            arm = (
                "composite"
                if arms.get("composite", {}).get("status") == "flat"
                else "plain"
            )
            rec = arms[arm]
            if rec["status"] != "flat" or not rec["media"]:
                continue
            d = folder / key / arm
            model = d / "model.smv"
            mapping = d / "model.smv.map.json"
            require(
                digest(model) == rec["model"] and digest(mapping) == rec["mapping"],
                "pair",
            )
            m = read(mapping)
            terms = questions(m)
            alias = h([rec["model"], terms])
            work.setdefault(alias, (model, terms))
            result[mode][key] = dict(
                alias=alias,
                arm=arm,
                objects=len(m["object_receipts"]),
                members=len(m.get("member_receipts", [])),
                jobs=rec["jobs"],
                media=rec["media"],
                material=rec["material"],
            )
        require(len(result[mode]) == summary["totals"][mode]["media"], "count")
    return result, work


def check_solver():
    require(
        digest(Path(shutil.which("NuSMV"))) == read(V / "v76/summary.json")["solver"],
        "NuSMV",
    )
    resource.setrlimit(resource.RLIMIT_AS, (8 * 1024**3, 8 * 1024**3))


def solve(d, model, terms, method, limit, audit):
    if not audit:
        d.mkdir(parents=True)
        write(d / "row.json", named.check(d, model, terms, method, 32, limit, True))
    r = read(d / "row.json")
    require(r["terms"] == terms, "query")
    recipes.parse(
        (d / "commands").read_text(), terms.keys(), 32 if method == "sat" else 0, True
    )
    reply = assess.verify_direct(d, model, terms, True)
    return dict(
        answer=reply,
        timeout=r["timeout"],
        exit=r["exit"],
        ms=r["elapsed_ms"],
        rss=r["rss_bytes"],
        log=r["log"],
    )


def run(a):
    check_solver()
    cohort, work = cases(a.root)
    mode = a.batch
    if mode == "pilot":
        ids = []
        for token in ("none", "region", "named"):
            subset = [r for r in cohort["external"].values() if r["material"] == token]
            ids.append(
                min(subset, key=lambda r: work[r["alias"]][0].stat().st_size)["alias"]
            )
    else:
        ids = list(work)
    method = "sat" if mode in ("pilot", "sat") else "backward"
    limit = 40
    print(mode, len(ids), flush=True)
    if not a.audit:
        (a.out / mode).mkdir(parents=True)
    emit(a.out / "cohort.json", cohort)

    def go(i):
        return solve(a.out / mode / i, *work[i], method, limit, a.audit)

    out = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for i, v in zip(ids, pool.map(go, ids), strict=True):
            out[i] = v
            if len(out) % 20 == 0:
                print(len(out), flush=True)
    emit(a.out / (mode + ".json"), out)
    for name in ("initial", "receipt", "member", "inconsistent", "detached"):
        print(
            name,
            Counter(v["answer"][name] for v in out.values() if name in v["answer"]),
        )
    if mode == "pilot":
        require(
            all(
                v["answer"]["initial"] == "reach"
                and v["answer"]["inconsistent"] == "unreachable"
                for v in out.values()
            ),
            "pilot",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["root", "out"]:
        p.add_argument(name, type=Path)
    p.add_argument("batch", choices=["pilot", "sat", "backward"])
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
