"""Compare two offline translations of a one-line dependency change."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def measure(binary, out, source):
    out.mkdir()
    model = out / "pair.smv"
    subprocess.run(
        [
            binary,
            "compile",
            D / source,
            D / "reader.yml",
            "--scenario",
            D / "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "outcomes",
            "--disable-cancel-input",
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
    return [
        reach(key) for key in ["saved_yes", "saved_no", "saved_branch", "sent_branch"]
    ]


def main():
    binary = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "target/release/workflow-smv"
    )
    outputs = ROOT / "outputs"
    outputs.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=outputs, prefix="receipt-timing-"))
    print(root)
    print(
        "|本命の保存job|復元ありで終了|復元なしで終了|同じ保存状態から両方|生成側終了後も両方|"
    )
    print("|---|---|---|---|---|")
    for name, label in [("parallel", "補助を待たない"), ("after", "補助の終了を待つ")]:
        row = measure(binary.resolve(), root / name, name + ".yml")
        print("|" + label + "|" + "|".join("可" if b else "不可" for b in row) + "|")
        require(row == [True, True, name == "parallel", False], name)


if __name__ == "__main__":
    main()
