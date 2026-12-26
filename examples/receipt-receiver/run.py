"""Reproduce the viewer's example on the local solver. Never execute an action or a workflow."""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

HOME = Path(__file__).resolve().parent
ROOT = HOME.parents[1]
V = ROOT / "experiments/provenance"
sys.path.insert(0, str(V / "v524"))
from control524 import MODES, encode, load, props, read, require, sha, signature
from threshold516 import plain

# Saved generation a, not every generation called report. Values are sets of possible endings.
EXPECTED = {
    ("free", "base"): "GM",
    ("free", "read"): "PM",
    ("free", "skip"): "M",
    ("always", "base"): "M",
    ("always", "read"): "M",
    ("always", "skip"): "M",
}
ENDINGS = ("none", "G", "P", "GP", "M", "GM", "PM", "GPM")


def fixture(policy, mode):
    reader = (HOME / "reader.yml").read_text()
    if mode != "base":
        old, new = {
            "read": ("contents: write", "contents: read"),
            "skip": (
                "if: github.event.workflow_run.conclusion == 'failure'",
                "if: false",
            ),
        }[mode]
        require(reader.count(old) == 1, mode)
        reader = reader.replace(old, new)
    cfg = read((HOME / "settings.json").read_bytes())
    cfg["assume_overwrite_delete"] = policy == "always"
    y = {
        "source.yml": (HOME / "source.yml").read_bytes(),
        "reader.yml": reader.encode(),
        "settings.json": encode(cfg),
    }
    name = f"0124-{policy}-{mode}"
    ref = load(V / "v524/rest.json.gz")["rows"][name]
    require(signature(y) == ref["inputs"], name)
    return y, ref


def check_inputs():
    for policy, mode in product(("free", "always"), MODES):
        _, ref = fixture(policy, mode)
        possible = EXPECTED[policy, mode]
        require(
            ("G" in possible) == ref["positive"]["no_a_gain"]
            and ("P" in possible) == ref["positive"]["no_a_plain"],
            mode,
        )


def run(binary, folder, case):
    policy, mode = case
    y, ref = fixture(*case)
    d = folder / (policy + "-" + mode)
    d.mkdir()
    for n, v in y.items():
        (d / n).write_bytes(v)

    def invoke(action, *args):
        filename = d / (action + ".json")
        with filename.open("xb") as out, (d / (action + ".stderr")).open("xb") as err:
            p = subprocess.run(
                [binary, action, *args], cwd=d, stdout=out, stderr=err, check=False
            )
        require(not p.returncode, f"{action} did not finish. See {d}")

    invoke(
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--no-job-limit",
        "--compare-initial-outcomes",
        "--exact-receipt-outcomes",
        "--output",
        "pair.smv",
    )
    raw = (d / "pair.smv").read_bytes()
    require(
        sha(raw) == ref["raw"],
        f"generated SMV differs from the recorded 0124 input in {d}",
    )
    meta = read((d / "pair.smv.map.json").read_bytes())
    q = props(meta)
    q.update({plain(i): meta["properties"][plain(i)] for i in range(8)})
    core = b"".join(
        s for s in raw.splitlines(keepends=True) if not s.startswith(b"CTLSPEC NAME ")
    )
    require(b"CTLSPEC" not in core, "unexpected specification")
    (d / "check.smv").write_bytes(
        core + "".join(f"CTLSPEC NAME {n} := {e};\n" for n, e in q.items()).encode()
    )
    (d / "check.smv.map.json").write_bytes(
        encode({**meta, "properties": q, "primary_property": "no_pr_artifact_boundary"})
    )
    invoke(
        "verify",
        "check.smv",
        "--answers-only",
        "--monolithic",
        "--large-bdd-tables",
        "--dependency-order",
        "--timeout",
        "180",
        "--log",
        "check.log",
    )
    result = read((d / "verify.json").read_bytes())
    require(
        result["status"] == "completed-with-unknown-coverage"
        and result["initial_states_nonempty"]
        is result["ctl_initial_states_nonempty"]
        is result["answers_only"]
        is True
        and "No deadlock state exists" in (d / "check.log").read_text(),
        d,
    )
    rows = result["properties"]
    table = {r["expression"]: r["value"] for r in rows}
    require(
        len(table) == len(rows) == len(q)
        and set(table) == set(q.values())
        and all(type(v) is bool for v in table.values()),
        d,
    )
    hit = {n: not table[e] for n, e in q.items()}
    require(all(hit[n] == v for n, v in ref["positive"].items()), d)
    actual = [val for i, val in enumerate(ENDINGS) if hit[plain(i)]]
    require(actual == [EXPECTED[case]], (case, actual))
    return [
        policy,
        mode,
        *[
            ("到達" if hit[n] else "不達")
            for n in (
                "no_pr_artifact_boundary",
                "no_failure_receipt",
                "no_success_receipt",
            )
        ],
        actual[0],
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-inputs", action="store_true")
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    if args.check_inputs:
        if args.binary is not None or args.output is not None:
            parser.error("--check-inputs takes no paths")
        check_inputs()
        print("6 recorded inputs OK")
        sys.exit(0)
    if args.binary is None or args.output is None:
        parser.error("provide a workflow-smv binary and a new output directory")
    check_inputs()
    args.output.mkdir(parents=True)
    print("削除\t受信条件\t権限差\t失敗側復元\t成功側復元\taの保存後")
    with ThreadPoolExecutor(2) as pool:
        for row in pool.map(
            lambda c: run(args.binary.resolve(), args.output, c), EXPECTED
        ):
            print(*row, sep="\t", flush=True)
