"""End-to-end CLI control for the self-contained example in docs/usage.md."""

import json
import subprocess
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(binary, dest):
    dest.mkdir()
    for fork, send in product(("true", "false"), repeat=2):
        folder = dest / f"fork-{fork}-send-{send}"
        folder.mkdir()
        options = [
            "--trace-lineage",
            "object_0:color.txt",
            "--lineage-receipt",
            "1:0",
            "--lineage-destination",
            "/workspace/store/color.txt",
            "--l2-site",
            "1:1",
            "--trace-write-scope",
            "contents",
            "--no-opaque-reads",
            "--run",
            "run0",
            "--fork",
            fork,
            "--send-write-tokens",
            send,
        ]
        with (folder / "compile.log").open("xb") as output:
            subprocess.run(
                [
                    binary,
                    "compile",
                    HERE / "synthetic.yml",
                    "--output",
                    "result.smv",
                    *options,
                ],
                cwd=folder,
                stdout=output,
                stderr=subprocess.STDOUT,
                check=True,
            )
        with (folder / "answer.json").open("xb") as output:
            subprocess.run(
                [
                    binary,
                    "verify",
                    "result.smv",
                    "--log",
                    "check.log",
                    "--timeout",
                    "15",
                ],
                cwd=folder,
                stdout=output,
                check=True,
            )
        answer = json.loads((folder / "answer.json").read_bytes())
        if (
            answer["status"] != "completed-within-finite-model"
            or answer["initial_states_nonempty"] is not True
        ):
            raise ValueError(folder)
        for expr, expected in [
            ("AG !received_explicit_member_read", False),
            ("AG !l2_target", fork == "true" and send == "false"),
        ]:
            [value] = [
                p["value"] for p in answer["properties"] if p["expression"] == expr
            ]
            if value is not expected:
                raise ValueError((folder, expr, value))
        print(folder.name, "member read: yes, L2:", not value)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
