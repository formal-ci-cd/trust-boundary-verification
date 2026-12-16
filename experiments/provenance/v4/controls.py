"""Proof, non-vacuity and deliberate corruption controls on tiny models."""

import subprocess
import sys
from pathlib import Path

from cohort import COMMANDS, consistency, induction, load, objects, receipt, require


def exercise(binary, out):
    out.mkdir()
    receipt.controls(binary, out)
    consistency.controls(binary, out / "save")
    for kind, cmd in COMMANDS.items():
        for name in ["normal", "skip", "initial"]:
            d = (
                out / "save" / ("fault" if name == "initial" else name)
                if kind == "save"
                else out / name
            )
            if kind == "save":
                text = induction.augment((d / "model.smv").read_text())
            elif kind == "member":
                text = (d / "model.smv").read_text()
            else:
                subprocess.run(
                    [
                        binary,
                        "compile",
                        "0.yml",
                        "1.yml",
                        "--scenario",
                        "scenario.json",
                        "--trace-object-receipts",
                        "--output",
                        "objects.smv",
                    ],
                    cwd=d,
                    capture_output=True,
                    check=True,
                )
                m = load(d / "objects.smv.map.json")
                text = objects.questions(m, (d / "objects.smv").read_text())[0]
                if name == "initial":
                    flag = m["object_receipts"][0]["received"]
                    text = text.replace(
                        "init(" + flag + ") := FALSE;", "init(" + flag + ") := TRUE;"
                    )
            (d / (kind + ".smv")).write_text(text)
            p = subprocess.run(
                ["NuSMV", "-int"],
                check=False,
                cwd=d,
                input=cmd.replace(b"model.smv", (kind + ".smv").encode()),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=90,
            )
            (d / (kind + ".log")).write_bytes(p.stdout)
            actual = decode(kind, p.stdout, p.returncode)
            print(kind, name, actual)
            require(
                actual
                == {
                    "invariant": "counterexample" if name == "initial" else "proved",
                    "existence": "absent" if name == "skip" else "present",
                },
                "control mismatch",
            )


def decode(kind, data, rc):
    if kind == "save":
        return consistency.decode(data, rc, "!v3_not_inductive", "!v3_created")
    return receipt.decode(data, rc)


if __name__ == "__main__":
    exercise(*(Path(x).resolve() for x in sys.argv[1:]))
