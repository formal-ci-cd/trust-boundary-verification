"""Link a clean archive build to the stored model and query summaries. Run on the build host."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def data(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(v, n):
    if not v:
        raise ValueError(n)


def main(a):
    v = a.tree / "experiments/provenance"
    output = a.out
    clean = a.clean.read_text()
    checks = a.matrix.read_text()
    binary = sha(a.binary)
    tests = [
        tuple(map(int, p))
        for p in re.findall(
            r"^test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;",
            clean,
            re.M,
        )
    ]
    check(
        "COMPLETE" in clean.splitlines()
        and "TESTS-DONE" in clean.splitlines()
        and binary in clean,
        "build",
    )
    check(
        [t for t in tests if any(t)] == [(47, 0, 0), (632, 0, 2), (1, 0, 0)], "suites"
    )
    manifest = {}
    for name, path in [
        ("v50/summary.json", "rollup.json"),
        ("v60/score.json", "score.json"),
        ("v66/after.json", "cli/summary.json"),
        ("v67/rebuild.json", "models/summary.json"),
        ("v67/controls.json", "controls.json"),
    ]:
        before = sha(v / name)
        check(before == sha(a.cases / path), name)
        manifest[name] = before
    check(
        "8 x 1000 records identical, including model and map digests" in checks
        and "DONE" in checks.splitlines(),
        "sample",
    )
    sample = data(a.sample)
    old = data(v / "v61/matrix.json")
    check(
        sample.pop("binary") == binary
        and old.pop("binary") != binary
        and old == sample,
        "rows",
    )
    check(
        all(
            data(v / p)["binary"] == binary
            for p in ("v66/after.json", "v67/controls.json", "v67/rebuild.json")
        ),
        "binary",
    )
    result = dict(
        commit="73afbd9a538309dc5e9f327fbc3c9745633c6598",
        binary=binary,
        build_log=sha(a.clean),
        matrix_log=sha(a.matrix),
        matched=manifest,
        suites=[
            dict(passed=p, failed=f, ignored=i) for p, f, i in tests if p or f or i
        ],
        records=sample["records"],
    )
    if not a.audit:
        with output.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    check(data(output) == result, "summary")
    print(result["suites"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("tree", "binary", "clean", "matrix", "cases", "sample", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
