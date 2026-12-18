"""Synthetic two-valued intervention. Requires only a local compiler and NuSMV."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import certify
import prefix
from cohort import compile_one
from intervene import execute, identify, read, require, write
from named import run_process


def run(a, flow, replace):
    root = a.output / ("replace" if replace else "direct") / flow
    root.mkdir(parents=True)
    source = root / "input.yml"
    extra = "      - run: rm answer.txt\n      - run: make again\n" if replace else ""
    source.write_text(
        """on: push
permissions:
  contents: read
jobs:
  reader:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {path: store, key: k, version: v1}
      - run: make
"""
        + extra
        + "      - run: cat answer.txt\n"
    )
    scenario = {
        "operation_outcome": True,
        "cache_inventory_complete": True,
        "runs": [
            {
                "run": "run0",
                "event": "push",
                "base_branch": "main",
                "default_branch": "main",
            }
        ],
        "cache_inventory": [
            {
                "id": "sample",
                "created_order": 1,
                "scope": {"branch": "main"},
                "key": "k",
                "path": "/workspace/store",
                "untrusted": False,
                "version": "v1",
                "members": [{"relative_path": "item.txt", "contents": ["sample\n"]}],
            }
        ],
    }
    write(root / "scenario.json", scenario)
    row = compile_one(
        a.binary.resolve(),
        root,
        source,
        "model",
        [
            "--track-received-paths",
            "--opaque-flow",
            flow,
            "--scenario",
            (root / "scenario.json").resolve(),
        ],
    )
    require(row["flat"], "model")
    src = root / "model"
    d = root / "first"
    d.mkdir()
    m = read(src / "model.smv.map.json")
    code = (src / "model.smv").read_text()
    q = {"explicit": "received_explicit_shared_read"}
    p = prefix.compose(code, q, (0,))
    mask = "file_j0_v" + b"/workspace/answer.txt".hex()
    p += f"TRANS write_{mask} = create_file\n"
    for field in m["opaque_reads"].get("path_choices") or []:
        require(False, "unexpected mask " + field)
    (d / "prefix.smv").write_text(p)
    (d / "commands").write_text(prefix.request(q, 10))
    r = run_process(["NuSMV", "-int"], d, d / "search.log", d / "commands", 60)
    text = (d / "search.log").read_text(errors="replace")
    depth = prefix.decode(text, q, 10, not r["timeout"] and not r["exit"])["explicit"]
    require(depth is not None, "no candidate")
    certify.frame(code, text, "explicit", depth, m, None, q, d / "trace.xml")
    cert = certify.replay(
        src,
        d,
        d / "trace.xml",
        argparse.Namespace(fast_exit=True, replay_timeout=60),
        depth,
    )
    require(cert["accepted"], "base replay")
    saved = identify(src, d, flow)
    require(
        saved[-1]["write_at"] == depth - 1 and depth == (6 if replace else 4), "order"
    )
    args = argparse.Namespace(flow=flow, audit=False, timeout=60, dry=False, dest=root)
    execute(args, saved)
    args.audit = True
    execute(args, saved)
    out = read(root / flow / "summary.json")
    return {
        k: v
        for k, v in out.items()
        if k not in ["rss_bytes", "time_ms", "changed_state_fields", "unchanged_inputs"]
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    a.output.mkdir()
    records = [
        run(a, flow, replace)
        for replace in [False, True]
        for flow in ["all", "per-output"]
    ]
    write(a.output / "summary.json", records)
