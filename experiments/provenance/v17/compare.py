"""Matched sensitivity controls. Only workflow-smv and NuSMV are run."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path


def run(d, cmd, name):
    p = subprocess.run(cmd, cwd=d, check=False, capture_output=True)
    (d / name).write_bytes(p.stdout)
    (d / (name + ".stderr")).write_bytes(p.stderr)
    p.check_returncode()
    return p.stdout


def check(ok, key):
    if not ok:
        raise ValueError(key)


def compare(binary, out):
    out.mkdir()
    scenario = {
        "runs": [
            {
                "run": "run0",
                "event": "push",
                "base_branch": "main",
                "default_branch": "main",
            }
        ],
        "cache_inventory_complete": True,
        "operation_outcome": True,
        "cache_inventory": [
            {
                "id": "stock",
                "key": "k",
                "version": "v1",
                "created_order": 1,
                "scope": {"branch": "main"},
                "path": "/workspace/store",
                "untrusted": True,
                "members": [{"relative_path": "item.txt", "contents": ["sample\n"]}],
            }
        ],
    }
    prior = "      - run: echo local > store/item.txt\n"
    cat = "      - run: cat store/item.txt"
    cases = {
        "opaque": "      - run: make install",
        "explicit": cat,
        "overwrite": prior + cat,
    }
    inventory = json.dumps(scenario, sort_keys=True)
    report = {}
    for label, step in cases.items():
        d = out / label
        d.mkdir()
        text = (
            """on: push
jobs:
  reader:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/cache/restore@v4
        with: {key: k, path: store, version: v1}
"""
            + step
            + "\n"
        )
        (d / "input.yml").write_text(text)
        (d / "scenario.json").write_text(inventory)
        pair = {"yaml_sha": sha256(text.encode()).hexdigest()}
        for mode, option in [
            ("free", "--trace-opaque-reads"),
            ("off", "--no-opaque-reads"),
        ]:
            smv = mode + ".smv"
            run(
                d,
                [
                    binary,
                    "compile",
                    "input.yml",
                    "--scenario",
                    "scenario.json",
                    option,
                    "--output",
                    smv,
                ],
                mode + ".compile",
            )
            meta = json.loads((d / (smv + ".map.json")).read_bytes())
            study = meta["opaque_reads"]
            check(study["disabled"] == (mode == "off"), "mode")
            r = json.loads(
                run(
                    d,
                    [binary, "verify", smv, "--log", mode + ".log", "--timeout", "40"],
                    mode + ".json",
                )
            )
            check(r["initial_states_nonempty"] and r["exit_code"] == 0, "invalid run")

            def reach(name, record=r):
                [v] = [
                    p["value"]
                    for p in record["properties"]
                    if p["expression"] == "AG !" + name
                ]
                return not v

            pair[mode] = {
                "received": reach("untrusted_transfer"),
                "explicit": reach("privileged_explicit_file_read"),
                "possible": reach("privileged_opaque_may_read"),
                "declined": any(reach(s["untrusted_not_read"]) for s in study["sites"]),
            }
            check(
                pair[mode]
                == {
                    "received": True,
                    "explicit": label == "explicit",
                    "possible": label == "opaque" and mode == "free",
                    "declined": label == "opaque",
                },
                label,
            )
        check(
            (d / "input.yml").read_text() == text
            and (d / "scenario.json").read_text() == inventory,
            "input drift",
        )
        check(
            (d / "free.smv").read_text()
            == (d / "off.smv").read_text().replace("TRANS !may_read_j0\n", ""),
            "model drift",
        )
        report[label] = pair
    (out / "results.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )
    print(report)


if __name__ == "__main__":
    compare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
