"""Two inputs, two outputs, four dependency bits. No external commands from the YAML."""

import argparse
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from types import SimpleNamespace

from grid import digest, require, solve, write

YAML = """on: push
permissions:
  contents: write
jobs:
  process:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {path: a, key: a, version: v1}
      - uses: actions/cache/restore@v4
        with: {path: b, key: b, version: v1}
      - run: make
      - run: cat x.txt
      - run: cat y.txt
"""


def design(root):
    root.mkdir()
    (root / "input.yml").write_text(YAML)
    cases = {}
    for tracked, strict in product("ab", (False, True)):
        key = tracked + str(int(strict))
        config = {
            "runs": [
                {
                    "run": "run0",
                    "event": "push",
                    "base_branch": "main",
                    "default_branch": "main",
                }
            ],
            "operation_outcome": True,
            "cache_inventory_complete": True,
            "cache_inventory": [
                {
                    "id": name,
                    "key": name,
                    "version": "v1",
                    "scope": {"branch": "main"},
                    "created_order": i + 1,
                    "untrusted": name == "b",
                    "path": "/workspace/" + name,
                    "members": [{"relative_path": "f", "contents": ["same\n"]}],
                }
                for i, name in enumerate("ab")
            ],
            "trace_lineage": "object_" + str("ab".index(tracked)) + ":f",
            "track_received_paths": True,
            "per_path_opaque_reads": True,
            "opaque_flow": "per-edge",
        }
        if strict:
            config["lineage_require_untrusted"] = True
        write(root / (key + ".json"), config)
        expected = {}
        for bits in product((False, True), repeat=4):
            links = dict(zip(product("ab", "xy"), bits, strict=True))
            values = {"initial": True, "complete": True}
            for dest in "xy":
                origin = links[tracked, dest] and (not strict or tracked == "b")
                risk = links["b", dest]
                values["from_" + dest] = origin
                values["untrusted_" + dest] = risk
                values["joint_" + dest] = origin and risk
                values["shared_" + dest] = links["a", dest] or risk
            expected["".join(str(int(v)) for v in bits)] = {
                k: "reach" if v else "unreachable" for k, v in values.items()
            }
        cases[key] = {
            "expected": expected,
            "scenario": digest(root / (key + ".json")),
            "input": digest(root / "input.yml"),
        }
    write(root / "plan.json", cases)
    print(digest(root / "plan.json"))


def compile_input(a, key, case):
    dest = a.output / key
    dest.mkdir()
    require(
        digest(a.root / "input.yml") == case["input"]
        and digest(a.root / (key + ".json")) == case["scenario"],
        key,
    )
    cmd = [
        a.binary.resolve(),
        "compile",
        "input.yml",
        "--scenario",
        key + ".json",
        "--output",
        (dest / "base.smv").resolve(),
    ]
    with (dest / "compile.log").open("xb") as log:
        subprocess.run(
            cmd, cwd=a.root, stdout=log, stderr=subprocess.STDOUT, check=True
        )
    m = json.loads((dest / "base.smv.map.json").read_bytes())
    require(
        m["opaque_reads"]["flow"] == "per-edge"
        and m["lineage"].get("require_untrusted", False) == (key[1] == "1"),
        key,
    )
    require(not m["received_reads"]["missing"], key)
    bodies = m["opaque_reads"]["path_choices"]
    by_path = {m["variables"][f]["source"]: f for f in bodies}
    require(len(by_path) == 6, key)
    symbols = {s["symbol"]: s for s in m["use_sites"]}
    terms = {
        "initial": "TRUE",
        "complete": "(pc_j0 = done & "
        + " & ".join(r["received"] for r in m["member_receipts"])
        + ")",
    }
    for item in m["received_reads"]["explicit"]:
        s = symbols[item["site"]]
        tag = Path(s["file"]).stem
        for what, field in {
            "from": item["member_read"],
            "untrusted": s["privileged_symbol"],
            "joint": item["member_privileged_untrusted_read"],
            "shared": item["shared_read"],
        }.items():
            terms[what + "_" + tag] = f"({terms['complete']} & {field})"
    require(len(terms) == 10 and len(m["member_receipts"]) == 2, key)
    for r in m["member_receipts"]:
        require(
            r["destination"]
            == "/workspace/" + "ab"[int(r["object"].split("_")[1])] + "/f",
            key,
        )
    controls = ["TRANS may_read_j0"]
    for name, field in by_path.items():
        controls.append("TRANS " + ("" if name.endswith("/f") else "!") + bodies[field])
        controls.append(
            "TRANS write_"
            + field
            + " = "
            + ("create_file" if name.endswith(".txt") else "keep_file")
        )
    edges = {
        (
            by_path["/workspace/" + start + "/f"],
            by_path["/workspace/" + end + ".txt"],
        ): i
        for i, (start, end) in enumerate(product("ab", "xy"))
    }
    raw = (dest / "base.smv").read_text().split("\nCTLSPEC ")[0]
    require(
        len([field for field in m["variables"] if field.startswith("depends_")]) == 36,
        key,
    )
    for bits in case["expected"]:
        d = dest / bits
        d.mkdir()
        extra = []
        for edge in product(by_path.values(), repeat=2):
            flag = "depends_" + edge[0] + "_to_" + edge[1]
            require(flag in m["variables"], flag)
            take = edge in edges and bits[edges[edge]] == "1"
            extra.append("TRANS " + ("" if take else "!") + flag)
        (d / "model.smv").write_text(raw + "\n" + "\n".join(controls + extra) + "\n")
    return terms


def main(a):
    if not a.pin:
        return design(a.root)
    plan = a.root / "plan.json"
    require(digest(plan) == a.pin, "plan")
    data = json.loads(plan.read_bytes())
    a.output.mkdir()
    tasks = []
    for key, case in data.items():
        queries = compile_input(a, key, case)
        tasks.extend((key, bits, queries) for bits in case["expected"])
    require(len(tasks) == 64, "conditions")

    def one(task):
        key, bits, terms = task
        d = a.output / key / bits
        row = {"key": key, "bits": bits, "model": digest(d / "model.smv")}
        for method in ("sat", "backward"):
            params = SimpleNamespace(method=method, bound=16, timeout=80)
            wd = d / method
            wd.mkdir()
            row[method] = solve(params, key + bits, d, wd, terms)["answers"]
        return row

    with ThreadPoolExecutor(a.workers) as pool:
        results = list(pool.map(one, tasks))
    write(a.output / "records.json", results)
    delta = []
    counts = {k: Counter() for k in data}
    for row in results:
        key, bits = row["key"], row["bits"]
        for method in ("sat", "backward"):
            for q, v in data[key]["expected"][bits].items():
                if v != row[method][q]:
                    delta.append([key, bits, method, q, v, row[method][q]])
        counts[key].update(k for k, v in row["sat"].items() if v == "reach")
    write(
        a.output / "summary.json",
        {
            "pin": a.pin,
            "counts": counts,
            "differences": delta,
            "models": len(results),
            "per_solver": sum(len(r["sat"]) for r in results),
        },
    )
    print(counts, len(delta), delta[:3])
    require(not delta, "unexpected results")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--pin")
    main(p.parse_args())
