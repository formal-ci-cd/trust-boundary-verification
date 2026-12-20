"""Offline P2 correctness trials. No user YAML, shell or network execution."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import os, sys, subprocess, itertools, argparse, json
from design import sha, fixture, canonical, generate

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v77"))
from receipt77 import check_solver, solve, emit, read, digest, require

PIN = "f278458b2fa38846fecaf422d880b7dd00b7ed4511d2d823a353bc33d542e66b"
FIRST = "c94581565ed0ada9ae6c5c022d53d1390291e27f393ecacc598c86193795122d"


def build(b, d, inputs, audit, extra=()):
    args = [
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--output",
        "pair.smv",
        *extra,
    ]
    if not audit:
        d.mkdir(parents=True)
        for name, v in inputs.items():
            with (d / name).open("xb") as f:
                f.write(v)
        with (d / "compile.log").open("xb") as f:
            p = subprocess.run(
                [b, *args], cwd=d, stdout=f, stderr=subprocess.STDOUT, check=False
            )
        emit(
            d / "cmd.json",
            dict(args=args, code=p.returncode, log=digest(d / "compile.log")),
        )
    r = read(d / "cmd.json")
    require(
        r["code"] in (0, 1)
        and r["args"] == args
        and digest(d / "compile.log") == r["log"]
        and all((d / n).read_bytes() == v for n, v in inputs.items()),
        "compile",
    )
    if r["code"]:
        msg = (d / "compile.log").read_text()
        return next(
            (
                t
                for t in [
                    "no-object-candidate",
                    "no-named-member",
                    "placement-unexpressed",
                ]
                if t in msg
            ),
            "other",
        )
    return read(d / "pair.smv.map.json")


def terms(m, medium):
    pair = m["run_pair"]
    require(
        m["primary_property"] == "no_run_pair_placement"
        and m["properties"][m["primary_property"]] == "AG !run_pair_placement",
        "primary",
    )
    require(
        pair["from"] == 0 and pair["to"] == 1 and not pair["without_named_member"],
        "run",
    )
    [p] = pair["placements"]
    [r] = m["member_receipts"]
    [o] = m["objects"]
    require(
        not o.get("initial")
        and o["job"] == 0
        and o["step"] == 1
        and o["cache"] == (medium == "cache"),
        "origin",
    )
    expected = (
        "/workspace/" + ("container" if medium == "cache" else "inbox") + "/sample.txt"
    )
    require(
        p["member_receipt"] == r["received"]
        and (r["object"], r["job"], r["step"], r["relative_path"], r["destination"])
        == (o["id"], 1, 0, "sample.txt", expected),
        "binding",
    )
    require(
        all(r[k] == v for k, v in p["receipt"].items())
        and not m["received_reads"]["missing"],
        "receipt",
    )
    name = p["file"]
    return dict(
        initial="TRUE",
        save=o["id"],
        receipt=r["received"],
        place="run_pair_placement",
        kept=f"(run_pair_placement & pc_j1 = done & {name} & {name}_shared)",
        orphan=f"(({p['placed']} & !{r['received']}) | (run_pair_placement xor {p['placed']}))",
        source_fork=f"(fork_r0 & {p['placed']} & {r['untrusted']})",
        scope=f"(fork_r0 & {p['placed']} & {r['scoped_write']['contents']})",
    )


def trial(b, d, r, audit, inputs=None, methods=("sat", "backward"), limit=90, extra=()):
    x = r["options"]
    files = fixture(x) if inputs is None else inputs
    require({k: sha(v) for k, v in files.items()} == r["files"], "frozen")
    m = build(b, d, files, audit, extra)
    if isinstance(m, str):
        return dict(status=m)
    model = d / "pair.smv"
    q = terms(m, x["medium"])
    require(q.keys() == r["expected"].keys(), "questions")
    records = {
        method: solve(d / method, model, q, method, limit, audit) for method in methods
    }
    row = dict(
        status="answered",
        model=digest(model),
        mapping=digest(d / "pair.smv.map.json"),
        methods=records,
    )
    ans = {}
    for t in q:
        values = set(v["answer"][t] for v in records.values()) - {"unknown"}
        require(len(values) <= 1, "disagreement")
        ans[t] = next(iter(values), "unknown")
    row["answers"] = ans
    row["mismatch"] = [
        t
        for t, v in ans.items()
        if v != "unknown" and (v == "reach") != r["expected"][t]
    ]
    row["unknown"] = [t for t, v in ans.items() if v == "unknown"]
    return row


def execute(a):
    check_solver()
    require(digest(a.plan) == PIN, "input revision")
    data = read(a.plan)
    require(generate() == data, "generation")
    original = {
        k: dict(r, files={n: sha(v) for n, v in fixture(r["options"], True).items()})
        for k, r in data.items()
    }
    require(sha(canonical(original)) == FIRST, "original")
    samples = {
        k: r
        for i, (k, r) in enumerate(data.items())
        if not a.small or i % 256 in (0, 2, 4, 8, 16, 32, 64, 128)
    }
    if not a.audit:
        a.out.mkdir()
    b = a.binary.resolve()
    version = digest(b)
    emit(a.out / "run.json", dict(binary=version, plan=PIN, keys=list(samples)))

    def go(k):
        return trial(b, a.out / k, samples[k], a.audit)

    with ThreadPoolExecutor(a.workers) as pool:
        rows = {}
        for n, (k, v) in enumerate(zip(samples, pool.map(go, samples), strict=True), 1):
            rows[k] = v
            if n % 128 == 0:
                print(n, flush=True)
    require(digest(b) == version, "compiler changed")
    emit(a.out / "results.json", rows)
    counts = Counter(r["status"] for r in rows.values())
    wrong = Counter(t for r in rows.values() for t in r.get("mismatch", []))
    missing = Counter(t for r in rows.values() for t in r.get("unknown", []))
    print(len(rows), counts, wrong, missing)
    for k in [k for k, r in rows.items() if r.get("mismatch")][:3]:
        print(k, rows[k]["answers"], data[k]["options"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for item in ("binary", "plan", "out"):
        p.add_argument(item, type=Path)
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    execute(p.parse_args())
