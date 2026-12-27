"""Rebuild all validation cases from frozen fixtures, without running any workload."""

import json
import subprocess
import sys
from pathlib import Path

from checker577 import V, check, encode, interpreters, need
from more577 import extra

sys.path.insert(0, str(V / "v564"))
from check554 import cohort, fixture, validate
from trial564 import MODES, TAGS, inputs


def cohort_files(original=None):
    if not original:
        fixed = validate()
        cases = {c.name(): c for c in cohort()}
        yield from extra(
            fixture(cases["parallel-success-11111"], fixed),
            fixture(cases["replace-success-11111"], fixed),
        )
        for c in cohort():
            yield "family-" + c.name(), fixture(c, fixed)
        ctx = ("a" * 40, "sample-owner/text", "sample-org/text")
    else:
        pr = json.loads((original / "records/pr.json").read_bytes())
        ctx = (
            pr["head"]["sha"],
            pr["head"]["repo"]["full_name"],
            pr["base"]["repo"]["full_name"],
        )
    for m in MODES:
        for t in TAGS:
            yield "fork-" + m + "-" + t, inputs(t, m, *ctx)


def run(lean, binary, out, original=None):
    out.mkdir()
    problems = []
    with interpreters(lean, out) as interp, (out / "results.jsonl").open("xb") as f:
        for name, files in cohort_files(original):
            try:
                row = check(binary, out / name, files, interp)
                if row["different"]:
                    problems.append(name)
            except (
                ValueError,
                TypeError,
                KeyError,
                OSError,
                subprocess.SubprocessError,
            ) as err:
                row = {"error": str(err), "B": None}
                problems.append(name)
            f.write(encode([name, row]))
            f.flush()
    need(not problems, ("not validated", problems))


if __name__ == "__main__":
    need(len(sys.argv) in (4, 5), "LEAN BINARY NEW_DIR [ARCHIVE]")
    run(*(Path(p).resolve() for p in sys.argv[1:]))
