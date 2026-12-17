"""A minimal before/after exclusion control. Record predictions before invoking the compiler."""

import argparse
import subprocess
from collections import Counter
from pathlib import Path

from checker16 import solve
from paired import get
from scan import digest, require, write

# Triples: upload ran, object exists, job done. 000 on a blocked path is not safety.
CONTROL = {
    # input       path         extra options                         free / input / selected
    "regular": ("a", "a", "", ["111", "111", "111"]),
    "absent": (None, "a", "", ["101", "000", "000"]),
    "skip": (None, "a", "skip", ["001", "001", "001"]),
    "hidden": (".a", ".a", "", ["101", "101", "000"]),
    "include": (".a", ".a", "include-hidden-files: true", ["111", "111", "111"]),
    "hidden_error": (".a", ".a", "if-no-files-found: error", ["100", "100", "000"]),
    "excluded": ("a", "|\n            a\n            !a", "", ["101", "101", "000"]),
    "ignored": (
        "a",
        "|\n            a\n            !a",
        "if-no-files-found: ignore",
        ["101", "101", "000"],
    ),
}
MODES = ["trace-upload-presence", "assume-upload-input", "assume-upload-present"]


def run(args):
    args.output.mkdir()
    design = []
    for name, (source, path, opt, expected) in CONTROL.items():
        yaml = ["on: push", "jobs:", "  s:", "    runs-on: ubuntu-latest", "    steps:"]
        if source:
            yaml.append("      - run: echo test > " + source)
        yaml.append("      - uses: actions/upload-artifact@v4")
        if opt == "skip":
            yaml.append("        if: false")
        yaml.extend(
            ["        with:", "          name: bundle", "          path: " + path]
        )
        if opt and opt != "skip":
            yaml.append("          " + opt)
        for mode, triple in zip(MODES, expected, strict=True):
            k = name + "_" + mode
            d = args.output / k
            d.mkdir()
            (d / "input.yml").write_text("\n".join(yaml) + "\n")
            design.append(
                {
                    "key": k,
                    "mode": mode,
                    "sha": digest(d / "input.yml"),
                    "prediction": triple,
                }
            )
    write(args.output / "design.json", design)
    counts = Counter()
    for task in design:
        k = task["key"]
        d = args.output / k
        require(digest(d / "input.yml") == task["sha"], "input drift")
        with (d / "compile.log").open("xb") as f:
            subprocess.run(
                [
                    args.binary.resolve(),
                    "compile",
                    "input.yml",
                    "--" + task["mode"],
                    "--operation-outcome",
                    "true",
                    "--output",
                    "model.smv",
                ],
                cwd=d,
                check=True,
                stdout=f,
                stderr=subprocess.STDOUT,
            )
        [a] = get(d / "model.smv.map.json")["upload_presence"]
        conditions = {
            "initial": "TRUE",
            "attempted": a["attempted"],
            "saved": "object_0",
            "done": "pc_j0 = done",
        }
        for args.method in ["bdd", "sat"]:
            dest = d / args.method
            dest.mkdir()
            result = solve(args, k, d, dest, conditions)["answers"]
            actual = "".join(
                {"reach": "1", "unreachable": "0", "unknown": "?"}[result[q]]
                for q in ["attempted", "saved", "done"]
            )
            require(actual == task["prediction"], f"{k}: {actual}")
            counts[args.method] += 3
    report = {
        "design": digest(args.output / "design.json"),
        "cases": len(design),
        "matched": counts,
    }
    print(report)
    write(args.output / "report.json", report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--bound", type=int, default=12)
    p.add_argument("--timeout", type=int, default=20)
    run(p.parse_args())
