"""Compile two tiny offline pairs and compare named handoffs in NuSMV."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
PROP = "no_denied_artifact_restored"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def solve(b, d, source, sender):
    d.mkdir()
    cfg = json.loads((D / "settings.json").read_bytes())
    rule = cfg["denied_artifact_route"]
    rule["from_job"] = sender
    (d / "settings.json").write_text(json.dumps(cfg))
    subprocess.run(
        [
            b,
            "compile",
            D / source,
            D / "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        check=True,
        cwd=d,
        stdout=subprocess.DEVNULL,
        timeout=60,
    )
    m = json.loads((d / "pair.smv.map.json").read_bytes())
    binding = m["run_pair"]["denied_artifact_route"]
    require(m["primary_property"] == PROP and binding["rule"] == rule, "wrong rule")
    require(m["disable_cancel_input"] and m["require_artifact_selection"], "scenario")
    require(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    report = subprocess.check_output(
        [
            b,
            "verify",
            "pair.smv",
            "--dynamic-reordering",
            "--log",
            "check.log",
            "--timeout",
            "60",
        ],
        cwd=d,
        timeout=70,
    )
    r = json.loads(report)
    require(
        r["status"].startswith("completed-")
        and r["initial_states_nonempty"]
        and r["ctl_initial_states_nonempty"]
        and "No deadlock state exists" in (d / "check.log").read_text(),
        "unresolved",
    )

    def possible(name):
        [ans] = [
            v["value"]
            for v in r["properties"]
            if v["expression"] == m["properties"][name]
        ]
        require(type(ans) is bool, "unanswered")
        return not ans

    return [
        possible(t)
        for t in ("no_denied_artifact_available", PROP, "no_pr_object_restored")
    ]


def main(b):
    first, second = [
        (D / f).read_text().splitlines() for f in ("source.yml", "replace.yml")
    ]
    require(
        [(a.strip(), c.strip()) for a, c in zip(first, second, strict=True) if a != c]
        == [("overwrite: false", "overwrite: true")],
        "one edit",
    )
    with tempfile.TemporaryDirectory() as temp:
        print("Bの上書き    調べる経路    指定元で保存    指定先へ復元    全体で復元")
        for source, allowed in [("source.yml", False), ("replace.yml", True)]:
            for sender in ("b", "c"):
                ans = solve(b, Path(temp) / (source + sender), source, sender)
                require(
                    ans == [True, sender == "c" or allowed, True], (source, sender, ans)
                )
                print(
                    "あり" if allowed else "なし",
                    "       " + sender.upper() + " → report",
                    *["          可" if x else "        不可" for x in ans],
                )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve()
        if len(sys.argv) > 1
        else D.parents[1] / "target/release/workflow-smv"
    )
