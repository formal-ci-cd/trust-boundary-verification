"""End-to-end CLI conversion, paired alternating order. No workflow is executed."""

import statistics
import subprocess
import sys
import time
from pathlib import Path

from fixtures156 import digest, dump, need


def main(base, after, d):
    bins = [base.resolve(), after.resolve()]
    d.mkdir()
    report = {}
    for kind, body in [
        ("literal", "run: echo alpha > card.txt"),
        ("variable", 'run: echo "$HOME" > card.txt'),
        ("metadata", "run: zstd -d --stdout sample.zst | wc -c"),
        (
            "script",
            "uses: actions/github-script@v7\n        with:\n          script: console.log('example')",
        ),
    ]:
        for size in [1, 16, 128, 256]:
            t = d / (kind + str(size))
            t.mkdir()
            text = (
                "name: Bench\non: push\njobs:\n  job:\n    runs-on: ubuntu-latest\n    steps:\n"
                + ("      - " + body + "\n") * size
            )
            (t / "input.yml").write_text(text)
            times = [[], []]
            expected = None
            for rep in range(6):
                for i in [1, 0] if rep % 2 else [0, 1]:
                    tag = f"m{rep}-{i}.smv"
                    start = time.perf_counter()
                    p = subprocess.run(
                        [
                            bins[i],
                            "compile",
                            "input.yml",
                            "--no-job-limit",
                            "--step-limit",
                            "256",
                            "--output",
                            tag,
                        ],
                        cwd=t,
                        capture_output=True,
                        check=False,
                        timeout=90,
                    )
                    elapsed = time.perf_counter() - start
                    need(not p.returncode, p.stderr.decode(errors="replace")[:200])
                    actual = tuple(
                        digest((t / (tag + ext)).read_bytes())
                        for ext in ["", ".map.json"]
                    )
                    expected = expected or actual
                    need(expected == actual, "changed output")
                    if rep:
                        times[i].append(elapsed)
            before, now = map(statistics.median, times)
            report[t.name] = {
                "smv": actual[0],
                "mapping": actual[1],
                "before": before,
                "after": now,
                "ratio": before / now,
                "seconds": times,
            }
            print(
                t.name,
                round(before, 4),
                round(now, 4),
                round(before / now, 2),
                flush=True,
            )
    dump(d / "bench.json", report)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
