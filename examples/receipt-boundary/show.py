"""Reproduce the same-name permission control without executing YAML or actions."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
SYMBOLS = (
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
    "pr_artifact_boundary",
)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def measure(b, d, source):
    d.mkdir()
    subprocess.run(
        [
            b,
            "compile",
            D / source,
            D / "reader.yml",
            "--scenario",
            D / "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=d,
        check=True,
        timeout=60,
        stdout=subprocess.DEVNULL,
    )
    m = json.loads((d / "pair.smv.map.json").read_bytes())
    require(m["primary_property"] == "no_pr_artifact_boundary", "primary")
    require(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "check model diagnostics",
    )

    def verify(stem, *flags):
        r = subprocess.run(
            [
                b,
                "verify",
                "pair.smv",
                "--timeout",
                "120",
                "--log",
                stem + ".log",
                *flags,
            ],
            cwd=d,
            check=True,
            capture_output=True,
            timeout=140,
        )
        (d / (stem + ".json")).write_bytes(r.stdout)
        obj = json.loads(r.stdout)
        require(
            obj["status"].startswith("completed-") and obj["initial_states_nonempty"],
            "no verdict",
        )
        return obj

    allctl = verify("all", "--dynamic-reordering")
    require(
        allctl["ctl_initial_states_nonempty"]
        and "No deadlock state exists" in (d / "all.log").read_text(),
        "domain",
    )
    stages = verify("stages", "--safety-only", "bdd-stages")
    row = []
    for symbol in SYMBOLS:
        [value] = [
            q["value"]
            for q in allctl["properties"]
            if q["expression"] == m["properties"]["no_" + symbol]
        ]
        require(
            type(value) is bool
            and stages["pr_stages"][symbol]
            == ("unreachable" if value else "reachable"),
            symbol,
        )
        row.append(not value)
    require(stages["property_value"] is (not row[-1]), "stage selector")
    return row


def main(binary):
    root = ROOT / "outputs"
    root.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="receipt-boundary-", dir=root))
    print(dest, flush=True)
    print("|Bのcontents|外部PR|対象保存|復元|書込み側の復元|権限差を伴う復元|")
    print("|---|---|---|---|---|---|")
    for role in ("write", "read"):
        row = measure(binary, dest / role, "sender-" + role + ".yml")
        require(row == [True, True, True, True, role == "read"], role)
        print("|" + role + "|" + "|".join("可" if x else "不可" for x in row) + "|")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(strict=True)
        if len(sys.argv) > 1
        else ROOT / "target/release/workflow-smv"
    )
