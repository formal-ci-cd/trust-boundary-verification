"""Run matched positive and negative receipt decisions. No user workflows execute."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from overwrite255 import encode, fixture, require, sha, table
from scale import build, check, record

PIN = "04c8ffc733715f41df6c6d95214189245497ef0e3537b760cbb434ac9568c319"
PROPS = {
    "b_saved": "no_denied_artifact_available",
    "b_report": "no_denied_artifact_restored",
    "c_report": "no_denied_artifact_restored",
}


def core(path):
    body = (path / "pair.smv").read_bytes()
    return sha(
        b"".join(
            line
            for line in body.splitlines(keepends=True)
            if not line.startswith((b"  denied_", b"CTLSPEC NAME no_denied_"))
        )
    )


def main(d, b, end, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = table()
    require(sha(encode(ref)) == PIN, "design")
    if pilot:
        ref = {k: v for k, v in ref.items() if k.startswith("03-")}
        require(len(ref) == 2, "pilot")
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "design": PIN,
        }

    meta = stamp()
    record(d / "meta.json", meta, audit)
    rows = {}
    expressions = {}
    for key, r in ref.items():
        models = {}
        for sender in ("b", "c"):
            q = {"args": [*r["args"], sender], "sha": r["sha"][sender]}
            path = d / (key + "-" + sender)
            row, expr = build(path, b, q, audit, generate=fixture, receipt_count=6)
            expressions[key, sender] = expr
            del row["checks"]
            models[sender] = {**row, "core": core(path)}
        require(
            models["b"]["core"] == models["c"]["core"]
            and models["b"]["model"] != models["c"]["model"],
            key,
        )
        rows[key] = {"models": models, "checks": {}}

    def decide(key, name):
        sender = name[0]
        base = rows[key]["models"][sender]
        expr = expressions[key, sender][PROPS[name]]
        return check(
            d / (key + "-" + sender),
            b,
            base,
            expr,
            name,
            end,
            audit,
            properties=PROPS,
            cap=4350,
        )

    with ThreadPoolExecutor(24) as pool:
        futures = {
            pool.submit(decide, k, n): (k, n) for k in reversed(ref) for n in PROPS
        }
        for f in as_completed(futures):
            k, n = futures[f]
            result = rows[k]["checks"][n] = f.result()
            if not audit:
                print(k, n, result["answer"], result["elapsed_ms"], flush=True)
    require(meta == stamp(), "tools")
    record(d / "results.json", rows, audit)
    mismatched = [
        (k, n)
        for k, r in rows.items()
        for n, q in r["checks"].items()
        if q["answer"] is not None and q["answer"] is not ref[k]["expected"][n]
    ]
    unknown = [
        (k, n)
        for k, r in rows.items()
        for n, q in r["checks"].items()
        if q["answer"] is None
    ]
    print(
        "questions",
        len(futures),
        "different",
        mismatched,
        "unknown",
        unknown,
        flush=True,
    )
    if pilot:
        require(not mismatched and not unknown, "pilot failed")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
