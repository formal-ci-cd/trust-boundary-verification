"""Repeat the four small cases; compare the claim and witness variability separately."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from demo import extract

HERE = Path(__file__).resolve().parent


def main(a):
    if not a.audit:
        a.dest.mkdir()
    cases = {}
    for i in range(10):
        d = a.dest / str(i)
        if not a.audit:
            env = dict(os.environ, PYTHONHASHSEED=str(i))
            with (a.dest / f"{i}.log").open("xb") as out:
                for args in [
                    [HERE / "mini.py", a.binary, d],
                    [HERE / "guards.py", d, d, d / "check.json", "--synthetic"],
                    [HERE / "demo.py", d, d / "demo.html"],
                ]:
                    subprocess.run(
                        [sys.executable, "-B", *args],
                        env=env,
                        check=True,
                        stdout=out,
                        stderr=subprocess.STDOUT,
                    )
        for item, expected in [
            ("summary.json", "mini.json"),
            ("check.json", "mini-guards.json"),
        ]:
            if (d / item).read_bytes() != (HERE / expected).read_bytes():
                raise ValueError(f"run {i}: {item}")
        data = (d / "demo.html").read_text().split("const data=", 1)[1]
        sample, offset = json.JSONDecoder().raw_decode(data)
        if not data[offset:].startswith(";"):
            raise ValueError("invalid data block")
        if len(sample) != 4 or (i and set(sample) != cases.keys()):
            raise ValueError("case keys")
        for key, result in sample.items():
            group, flow = key.split("-", 1)
            if (
                group not in ("direct", "replace")
                or flow not in ("all", "per-output")
                or extract(d, group, flow) != result
            ):
                raise ValueError("demo drift")
            frames = tuple(
                (row[side]["exists"], row[side]["shared"], row[side]["observed"])
                for row in result["rows"]
                for side in ["a", "b"]
            )
            cases.setdefault(key, []).append(
                (result["model"], result["before"], frames)
            )
    report = {}
    for key, rows in cases.items():
        counts = [len(set(group)) for group in zip(*rows, strict=True)]
        if counts[0] != 1:
            raise ValueError("model drift")
        report[key] = {
            "repeats": len(rows),
            "model_variants": counts[0],
            "trace_hashes": counts[1],
            "displayed_histories": counts[2],
            "variable_steps": [
                i + 1
                for i in range(len(rows[0][2]) // 2)
                if len({s[2][2 * i : 2 * i + 2] for s in rows}) > 1
            ],
            "same_final_observations": len({x[2][-2:] for x in rows}) == 1,
        }
        if not report[key]["same_final_observations"]:
            raise ValueError("read results drift")
    if not a.audit:
        with (a.dest / "variation.json").open("x") as f:
            print(json.dumps(report, sort_keys=True, indent=2), file=f)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
