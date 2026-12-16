"""Bind logs to expected paths, actual variables, and model bytes in both methods."""

import sys
from pathlib import Path

from layout import FILES, PIN, decode, digest, load, require


def compare(fixtures, bdd, sat):
    require(digest(fixtures / "expect.json") == PIN, "cohort")
    expected = load(fixtures / "expect.json")
    tables = []
    for root, kind in ((bdd, "bdd"), (sat, "sat")):
        data = load(root / "results.json")
        rows = data["rows"]
        require(data["method"] == kind and rows.keys() == expected.keys(), "methods")
        for label, v in rows.items():
            d = root / label
            m = load(d / "model.smv.map.json")
            require(
                any(
                    op["kind"] == "Download" for op in m["ir"]["jobs"][1]["steps"][0]["operations"]
                ),
                "download",
            )
            spec = expected[label]
            require(
                digest(d / "main.yml") == spec["sha"] and v["supported"] and v["ok"],
                "invalid fixture",
            )
            require(
                digest(d / "test.smv") == v["model"] and digest(d / "answer.log") == v["log"],
                "hash",
            )
            query = (d / "test.smv").read_text().split("\nDEFINE\n")[-1]
            term = " & ".join(
                ("" if k in spec["files"] else "!")
                + "file_j1_v"
                + ("/workspace/" + path).encode().hex()
                for k, path in FILES.items()
            )
            for key, op in [("exact", ""), ("wrong", "!")]:
                require(f"test_{key} := pc_j1 = done & object_0 & {op}({term});" in query, label)
            answers = decode((d / "answer.log").read_bytes(), ["done", "exact", "wrong"])
            require(v["answers"] == answers == {"done": True, "exact": True, "wrong": False}, label)
            command = (d / "commands").read_text().splitlines()
            require(command[1] == ("go" if kind == "bdd" else "go_bmc"), "engine")
        tables.append((data["binary"], {k: v["model"] for k, v in rows.items()}))
    require(tables[0] == tables[1], "byte mismatch")
    print(len(expected), "layouts verified")


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
