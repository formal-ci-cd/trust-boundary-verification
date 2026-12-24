"""Validate published aggregates; with four paths also compare a fresh synthetic replay."""

import argparse
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v294"), str(V / "v283")]
from recount283 import pack as path_table
from recount283 import recount as inspect_paths
from recount294 import pack as boundary_table
from recount294 import summarize


def need(ok, label):
    if not ok:
        raise ValueError(label)


def unique(items):
    data = dict(items)
    need(len(data) == len(items), "duplicate keys")
    return data


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def published():
    for key in ["v295/recount", "v301/check301", "v302/check302", "v304/both"]:
        subprocess.run([sys.executable, "-B", V / (key + ".py")], check=True)
    groups = summarize((V / "v294/rows.jsonl").read_bytes())
    for g, values in {
        "primary": [797, 669, 508, 410, 238, 238],
        "controls": [26, 25, 24, 19, 14, 11],
        "reorder": [128, 128, 64, 44, 25, 25],
    }.items():
        need(
            [
                groups[g][s]
                for s in ("ok", "context", "save", "restore", "write", "gain")
            ]
            == values,
            g,
        )
    sites = load(V / "v299/summary.json")
    gaps = load(V / "v303/summary.json")
    a = sites["counts"]["artifact"]
    need(
        a["complete"] + a["partial"] + a["missing"] + a["rejected"] == a["n"] == 272
        and a["complete"] - a["gap"] == 200
        and sum(gaps["rejected_inputs"]["artifact"].values()) == a["rejected"],
        "roots",
    )
    p = gaps["artifact_positions"]
    old = load(V / "v285/summary.json")
    need(
        sum(p.values()) == 825
        and sum(gaps["missing"]["layers"].values()) == p["missing"]
        and sum(old["layers"].values()) - p["missing"]
        == sites["deltas"]["changed_with_path_input"]
        == sites["deltas"]["changed_sites"]
        == 8,
        "positions",
    )
    grid = load(V / "v301/results.json")
    file = load(V / "v302/results.json")
    twins = load(V / "v304/results.json")
    tools = [sites["now"], sites["solver"]]
    need(
        grid["executables"]
        == twins["executables"]
        == [file["binary"], file["solver"]]
        == tools,
        "versions",
    )
    need(
        not grid["summary"]["unknown"]
        and not grid["summary"]["wrong"]
        and len(grid["summary"]["extra"]) == 30,
        "grid",
    )
    return sites


def compare(dirs, sites):
    panel, paths, small, full = dirs
    tools = [sites["now"], sites["solver"]]
    before = load(V / "v282/comparison.json")
    after = load(panel / "comparison.json")
    need(
        before["versions"]["after"][0]["meta"]["binary"] == sites["previous"],
        "baseline",
    )
    before["versions"]["after"][0]["meta"]["binary"] = tools[0]
    need(
        before == after
        and not after["changes"]
        and sha(panel / "traces.json") == sha(V / "v282/traces.json"),
        "previous answers or trace summaries",
    )
    count = sum(g["matching_answers"] for g in after["groups"].values())
    raw = paths / "results.json"
    data = load(raw)
    need(data["tools"] == [sites["previous"], *tools], "path tools")
    rows = path_table(raw.read_bytes())
    ref = inspect_paths(rows)
    need(
        rows.splitlines()[1:]
        == (V / "v283/answers.jsonl").read_bytes().splitlines()[1:],
        "path answers",
    )
    bound = boundary_table([small / "results.json", full / "results.json"])
    need(
        json.loads(bound.splitlines()[0])["tools"] == tools
        and bound.splitlines()[1:]
        == (V / "v294/rows.jsonl").read_bytes().splitlines()[1:],
        "boundary",
    )
    return {
        "tools": tools,
        "summary_hashes": [
            sha(panel / "comparison.json"),
            sha(panel / "traces.json"),
            sha(raw),
            sha(small / "results.json"),
            sha(full / "results.json"),
        ],
        "answers": count,
        "pairs": ref["pairs"],
        "routes": len(data["rows"]),
        "route_checks": sum(len(r[1]) for r in data["rows"]),
        "boundary_settings": len(bound.splitlines()) - 1,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--compare", type=Path, nargs=4, metavar=("PANEL", "PATHS", "SMALL", "FULL")
    )
    args = cli.parse_args()
    base = published()
    replay = load(Path(__file__).with_name("replay.json"))
    if args.compare:
        measured = compare(args.compare, base)
        need(measured == replay, "different raw replay or tool fingerprint")
    need(
        replay["tools"] == [base["now"], base["solver"]]
        and [
            replay[k]
            for k in ("answers", "pairs", "routes", "route_checks", "boundary_settings")
        ]
        == [5944, 1512, 5832, 174960, 1031],
        "inventory",
    )
    print(
        "OK", "including supplied replay" if args.compare else "published results only"
    )
