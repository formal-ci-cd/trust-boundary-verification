"""Closed artificial cases. The output is data only. No workflow or shell is executed."""

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path

CASES = {
    "direct": ("read",),
    "replaced": ("replace", "read"),
    "removed": ("remove", "read"),
    "skipped": ("skip",),
    "consumer-clean": ("replace", "make", "derived"),
    "opaque": ("make",),
    "retained": ("make", "read"),
    "derived": ("make", "derived"),
    "derived-clean": ("make", "constant", "derived"),
    "no-transfer": ("omit", "replace", "read"),
    "producer-clean": ("reset", "read"),
    "no-save": ("disable", "replace", "read"),
}
OPS = {
    "read": "cat store/item.txt",
    "remove": "rm store/item.txt",
    "replace": "echo sample > store/item.txt",
    "make": "make",
    "constant": "echo sample > result.txt",
    "derived": "cat result.txt",
    "skip": "cat store/item.txt\n        if: false",
}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def put(p, data):
    with p.open("x") as f:
        print(json.dumps(data, indent=2, sort_keys=True), file=f)


def reference(cmds, dirty, write, flow, off):
    # Enumerate terminal traces in a tiny environment, without reading SMV state.
    # This oracle is for the restricted cases only, with both jobs permitted to complete.
    outcomes = []
    for chosen, connected in product([False, True], repeat=2):
        if (off and chosen) or (flow == "all" and not connected):
            continue
        origin = {"seed"} if dirty else set()
        file = (
            None if "disable" in cmds else (set() if "reset" in cmds else origin.copy())
        )
        entry = None if "omit" in cmds else file
        local = entry.copy() if entry is not None else None
        product_value = None
        read = False
        possible = False
        for op in cmds:
            if op == "remove":
                local = None
            if op == "replace":
                local = set()
            if op == "make":
                used = local.copy() if chosen and local is not None else set()
                possible = "seed" in used
                product_value = used if connected else set()
            if op == "constant":
                product_value = set()
            if op in ("read", "derived"):
                data = local if op == "read" else product_value
                if data is None:
                    break
                read = "seed" in data
        else:
            full = entry is not None and "seed" in entry and write
            outcomes.append(
                {
                    "done": True,
                    "received_done": entry is not None,
                    "l1_done": full,
                    "direct_done": read and full,
                    "opaque_done": possible and full,
                    "direct_not_opaque": read and not possible and full,
                    "opaque_not_direct": possible and not read and full,
                    "both": possible and read and full,
                    "neither": not read and not possible and full,
                }
            )
    reachable = {
        "initial": True,
        "seed": True,
        "save": file is not None,
        "receipt": entry is not None,
        "source_chain": entry is not None and "seed" in entry,
        "l1": entry is not None and "seed" in entry and write,
    }
    for k in (
        "done",
        "received_done",
        "l1_done",
        "direct_done",
        "opaque_done",
        "direct_not_opaque",
        "opaque_not_direct",
        "both",
        "neither",
    ):
        reachable[k] = any(row[k] for row in outcomes)
    return {k: "reach" if v else "unreachable" for k, v in reachable.items()}


def material(d, medium, cmds, dirty, write):
    d.mkdir()
    upload = (
        """actions/upload-artifact@v4
        with: {name: carry, path: store/item.txt}"""
        if medium == "artifact"
        else """actions/cache/save@v4
        with: {key: carry, path: store, version: v1}"""
    )
    restore = (
        """actions/download-artifact@v4
        with: {name: carry, path: store}"""
        if medium == "artifact"
        else """actions/cache/restore@v4
        with: {key: carry, path: store, version: v1}"""
    )
    text = """on: push
jobs:
  a_prepare:
    permissions: {contents: read, actions: read}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: init, path: store, version: v1}
      - run: cat store/item.txt
"""
    if "reset" in cmds:
        text += "      - run: echo sample > store/item.txt\n"
    text += "      - uses: " + upload + "\n"
    if "disable" in cmds:
        text += "        if: false\n"
    text += (
        """  b_consume:
    permissions: {contents: """
        + ("write" if write else "read")
        + """, actions: read}
    runs-on: ubuntu-latest
    needs: a_prepare
    steps:
      - uses: """
        + restore
        + "\n"
    )
    if "disable" in cmds:
        text += "        continue-on-error: true\n"
    if "omit" in cmds:
        text += "        if: false\n"
    for op in cmds:
        if op in OPS:
            text += "      - run: " + OPS[op] + "\n"
    opts = {
        "operation_outcome": True,
        "runs": [
            {
                "run": "run0",
                "event": "push",
                "base_branch": "main",
                "default_branch": "main",
            }
        ],
        "cache_inventory_complete": True,
        "cache_inventory": [
            {
                "id": "example",
                "created_order": 1,
                "scope": {"branch": "main"},
                "key": "init",
                "path": "/workspace/store",
                "untrusted": dirty,
                "version": "v1",
                "members": [{"relative_path": "item.txt", "contents": ["sample\n"]}],
            }
        ],
        "track_received_paths": True,
        "per_path_opaque_reads": True,
        "trace_write_scopes": ["contents"],
        "trace_object_receipts": True,
        "assume_upload_input": True,
        "trace_lineage": "object_1:item.txt",
        "lineage_require_untrusted": True,
    }
    (d / "input.yml").write_text(text)
    put(d / "scenario.json", opts)
    return {p.name: sha(p) for p in sorted(d.iterdir())}


def main(d):
    d.mkdir()
    plan = {}
    for medium, name, dirty, write in product(
        ["artifact", "cache"], CASES, [True, False], [True, False]
    ):
        key = f"{medium}-{name}-{int(dirty)}{int(write)}"
        cmds = CASES[name]
        inputs = material(d / key, medium, cmds, dirty, write)
        modes = {}
        for flow, off in product(["all", "per-output"], [False, True]):
            modes[flow + ("-off" if off else "-free")] = {
                "off": off,
                "flow": flow,
                "expected": reference(cmds, dirty, write, flow, off),
            }
        plan[key] = {
            "medium": medium,
            "variant": name,
            "dirty": dirty,
            "write": write,
            "inputs": inputs,
            "modes": modes,
        }
    put(d / "design.json", plan)
    print(len(plan), sha(d / "design.json"))


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("folder", type=Path)
    main(arg.parse_args().folder)
