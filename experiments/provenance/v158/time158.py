import json
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


def build(path):
    import shutil

    subprocess.run(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--release",
            "--example",
            "path_cost",
        ],
        check=True,
    )
    with (
        path.open("xb") as out,
        Path("target/release/examples/path_cost").open("rb") as source,
    ):
        shutil.copyfileobj(source, out)
    path.chmod(0o755)


def measure(before, after, out):
    groups = defaultdict(lambda: [[], []])
    for i in range(7):
        for v in [0, 1] if i % 2 == 0 else [1, 0]:
            res = subprocess.check_output(
                [before if v == 0 else after], text=True, timeout=25
            )
            for line in res.splitlines():
                name, n, ns = line.split(",")
                groups[name][v].append(int(ns) / int(n))
    report = {}
    for name, (a, b) in groups.items():
        if len(a) != 7 or len(b) != 7:
            raise ValueError(name)
        report[name] = {
            "old_ns": a,
            "new_ns": b,
            "ratio": statistics.median(a) / statistics.median(b),
        }
        print(name, statistics.median(a), statistics.median(b), report[name]["ratio"])
    with out.open("x") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        build(Path(sys.argv[1]))
    else:
        measure(*map(Path, sys.argv[1:]))
