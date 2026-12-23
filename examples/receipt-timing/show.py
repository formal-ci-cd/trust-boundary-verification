"""Compare two offline translations of a one-line dependency change."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def measure(binary, out, source, *, compare=False, reader="reader.yml"):
    out.mkdir()
    model = out / "pair.smv"
    subprocess.run(
        [
            binary,
            "compile",
            D / source,
            D / reader,
            "--scenario",
            D / "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "outcomes",
            "--disable-cancel-input",
            *(["--compare-initial-outcomes"] if compare else []),
            "--output",
            model,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=60,
    )
    info = json.loads(Path(str(model) + ".map.json").read_bytes())
    log = out / "check.log"
    r = subprocess.run(
        [
            binary,
            "verify",
            model,
            "--dynamic-reordering",
            "--timeout",
            "60",
            "--log",
            log,
        ],
        check=False,
        capture_output=True,
        timeout=70,
    )
    (out / "report.json").write_bytes(r.stdout)
    require(r.returncode == 0, r.stderr.decode())
    rep = json.loads(r.stdout)
    require(
        rep["status"].startswith("completed-")
        and rep["initial_states_nonempty"]
        and rep["ctl_initial_states_nonempty"]
        and "No deadlock state exists" in log.read_text(),
        "domain",
    )
    require(
        info["require_artifact_selection"] and info["disable_cancel_input"], "control"
    )
    require(
        [d["code"] for d in info["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage changed",
    )
    ans = {row["expression"]: row["value"] for row in rep["properties"]}

    def reach(name):
        value = ans[info["properties"]["no_pr_outcome_" + name]]
        require(type(value) is bool, "missing answer")
        return not value

    for tag in ["saved", "sent"]:
        require(reach(tag) and not reach(tag + "_stuck"), "checkpoint")
    questions = ["saved_yes", "saved_no", "saved_branch", "sent_branch"]
    if compare:
        questions.insert(2, "saved_same_initial")
    return [reach(key) for key in questions]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "binary", nargs="?", type=Path, default=ROOT / "target/release/workflow-smv"
    )
    parser.add_argument("--compare-initial-outcomes", action="store_true")
    args = parser.parse_args()
    binary = args.binary.resolve()
    compare = args.compare_initial_outcomes
    outputs = ROOT / "outputs"
    outputs.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=outputs, prefix="receipt-timing-"))
    print(root)
    columns = [
        "条件",
        "復元ありで終了",
        "復元なしで終了",
        "同じ保存状態から両方",
        "生成側終了後も両方",
    ]
    cases = [("after", "補助の終了を待つ"), ("parallel", "補助を待たない")]
    if compare:
        columns.insert(3, "同じ初期状態から両方")
        cases.append(("head", "上流のブランチ名で判定"))
    print("|" + "|".join(columns) + "|")
    print("|" + "---|" * len(columns))
    for name, label in reversed(cases):
        head = name == "head"
        row = measure(
            binary,
            root / name,
            "after.yml" if head else name + ".yml",
            compare=compare,
            reader="by-head.yml" if head else "reader.yml",
        )
        print("|" + label + "|" + "|".join("可" if b else "不可" for b in row) + "|")
        expected = [True, True, name == "parallel", False]
        if compare:
            expected.insert(2, not head)
        require(row == expected, name)


if __name__ == "__main__":
    main()
