"""Scale only the neutral synthetic workspace. No external workflow execution."""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from grid import MODES, digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import named


def one(a, source, k, mode):
    d = a.output / f"{mode}-{k}"
    d.mkdir()
    shutil.copyfile(source / "input.yml", d / "input.yml")
    config = json.loads((source / "scenario.json").read_bytes())
    members = config["cache_inventory"][0]["members"]
    require(len(members) == 1 and members[0]["relative_path"] == "item.txt", "seed")
    members.extend(
        {"relative_path": f"other_{i}.txt", "contents": ["example\n"]}
        for i in range(1, k)
    )
    write(d / "scenario.json", config)
    cmd = [
        a.binary.resolve(),
        "compile",
        "input.yml",
        "--scenario",
        "scenario.json",
        "--output",
        "base.smv",
    ]
    if mode != "legacy":
        cmd += ["--opaque-flow", mode]
    build = named.run_process(cmd, d, d / "build.log")
    require(not build["exit"], d.name)
    m = json.loads((d / "base.smv.map.json").read_bytes())
    masks = m["opaque_reads"]["path_choices"]
    n = len(masks)
    require(n == k + 3, "path count")
    depends = sum(v.startswith("depends_") for v in m["variables"])
    require(
        depends == {"legacy": 0, "all": 0, "per-output": n, "per-edge": n * n}[mode],
        "dependency count",
    )
    inputs = []
    for field, mask in masks.items():
        path = m["variables"][field]["source"]
        selected = path == "/workspace/store/item.txt"
        inputs.extend(
            [
                "TRANS " + ("" if selected else "!") + mask,
                "TRANS write_"
                + field
                + " = "
                + (
                    "create_file"
                    if path in ("/workspace/first.txt", "/workspace/second.txt")
                    else "keep_file"
                ),
            ]
        )
    raw = (d / "base.smv").read_text().split("\nCTLSPEC ")[0]
    (d / "model.smv").write_text(raw + "\n" + "\n".join(inputs) + "\n")
    (d / "load.in").write_text(
        "read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho LOADED\nquit\n"
    )
    load = named.run_process(["NuSMV", "-int"], d, d / "load.log", d / "load.in", 60)
    log = (d / "load.log").read_text()
    require(not load["exit"] and "NuSMV > LOADED" in log, d.name)
    [bits] = re.findall(
        r"Number of bits: (\d+) \((\d+) frozen, (\d+) input, (\d+) state\)", log
    )
    left, right = [r["member_read"] for r in m["received_reads"]["explicit"]]
    terms = {
        "initial": "TRUE",
        "both": f"(pc_j0 = done & received_opaque_member_read & {left} & {right})",
        "single": f"(pc_j0 = done & received_opaque_member_read & {left} & !{right})",
    }
    expected = {
        "initial": "reach",
        "both": "reach",
        "single": "reach" if mode in ("per-edge", "per-output") else "unreachable",
    }
    row = {
        "mode": mode,
        "inputs": k,
        "paths": n,
        "dependency_inputs": depends,
        "bits": list(map(int, bits)),
        "bytes": (d / "base.smv").stat().st_size,
        "compile_ms": build["elapsed_ms"],
        "build_peak": build["rss_bytes"],
    }
    for method in ("sat", "backward"):
        q = d / method
        q.mkdir()
        info = named.check(q, d / "model.smv", terms, method, 16, 60)
        write(q / "record.json", info)
        require(
            all(v in ("unknown", expected[key]) for key, v in info["answers"].items()),
            "unexpected verdict",
        )
        row[method] = {
            key: info[key]
            for key in (
                "answers",
                "exit",
                "timeout",
                "elapsed_ms",
                "rss_bytes",
                "cpu_ms",
            )
        }
        print(d.name, method, info["elapsed_ms"], info["answers"], flush=True)
    write(d / "row.json", row)
    return row


def main(a):
    require(
        digest(a.input / "plan.json")
        == "d6d6887833dc5a012334339dfd9f23b32a95fc1ebf5c7a74bdba62e245bc3f79",
        "plan",
    )
    src = a.input / "legacy-11000"
    case = json.loads((a.input / "plan.json").read_bytes())[src.name]
    require(
        digest(src / "input.yml") == case["yaml"]
        and digest(src / "scenario.json") == case["scenario"],
        "source",
    )
    a.output.mkdir()
    rows = [one(a, src, k, mode) for k in (1, 2, 4, 8, 16, 32) for mode in MODES]
    write(a.output / "summary.json", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "input", "output"):
        p.add_argument(name, type=Path)
    main(p.parse_args())
