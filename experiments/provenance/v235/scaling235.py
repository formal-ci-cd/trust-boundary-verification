"""Preserve a one-line checkpoint contrast while varying irrelevant-job parallelism."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v234"), str(V / "v212")]
from panel212 import material
from timing234 import WAIT, encode, files, require, sha


def build(n, late, chain):
    inputs = files(["N", "C", True, "success", True], late)
    suffix = material(n, True)["source.yml"].removeprefix(
        material(3, True)["source.yml"]
    )
    require(suffix.count(b"runs-on:") == n - 3, "padding")
    if chain:
        for i in range(4, n):
            header = f"  author{i}:\n".encode()
            require(suffix.count(header) == 1, "job")
            suffix = suffix.replace(
                header, header + f"    needs: author{i - 1}\n".encode()
            )
    inputs["source.yml"] += suffix
    return inputs


def design():
    table = {}
    for n in [3, 8, 14, 20, 24, 28, 31]:
        for mode in ["wide", "chain"] if n > 3 else ["wide"]:
            for when in ["early", "late"]:
                late = when == "late"
                args = [n, late, mode == "chain"]
                y = build(*args)
                require(
                    y["source.yml"].replace(WAIT.encode(), b"")
                    == build(n, False, args[-1])["source.yml"],
                    "one line",
                )
                table[f"{n:02}-{mode}-{when}"] = {
                    "args": args,
                    "sha": {k: sha(v) for k, v in y.items()},
                    "expected": {"receipt": True, "branch": not late},
                }
    require(
        len(table) == len({r["sha"]["source.yml"] for r in table.values()}) == 26,
        "count",
    )
    return table


if __name__ == "__main__":
    print(sha(encode(design())))
