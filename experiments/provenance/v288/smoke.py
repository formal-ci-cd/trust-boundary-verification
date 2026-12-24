"""End-to-end replay on public inert fixtures. Never run the generated workflows."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

V = Path(__file__).resolve().parents[1]
ROOT = V.parents[1]
sys.path.insert(0, str(V / "v191"))
from series import frozen, material, require, sha


def invoke(args, d):
    run = subprocess.run(args, cwd=d, capture_output=True, timeout=120, check=False)
    require(run.returncode == 0, (args, run.stderr.decode()[:350]))
    return run.stdout


def timing():
    data = ROOT / "examples/receipt-timing"
    for label, writer, reader, initial, branch in [
        ("head", "after", "by-head", False, False),
        ("prior", "after", "reader", True, False),
        ("later", "parallel", "reader", True, True),
    ]:
        files = {
            name: (data / path).read_bytes()
            for name, path in [
                ("source.yml", writer + ".yml"),
                ("reader.yml", reader + ".yml"),
                ("settings.json", "settings.json"),
            ]
        }
        yield label, files, "pr", initial, branch


def serial():
    for kind in ("K", "R"):
        files = material("RA" + kind, "failure", True)
        cfg = json.loads(files["settings.json"])
        cfg["denied_artifact_route"] = {
            "from_job": "build",
            "from_step": 6,
            "to_job": "inspect",
            "to_step": 0,
            "name": "sample",
        }
        files["settings.json"] = frozen(cfg)
        yield "last-" + kind, files, "denied", True, kind == "R"


def check(d, b, label, files, prefix, initial, branch):
    d = d / label
    d.mkdir()
    for key, data in files.items():
        (d / key).write_bytes(data)
    invoke(
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "outcomes",
            "--disable-cancel-input",
            "--compare-initial-outcomes",
            "--output",
            "pair.smv",
        ],
        d,
    )
    model = (d / "pair.smv").read_bytes()
    raw = (d / "pair.smv.map.json").read_bytes()
    info = json.loads(raw)
    require(
        info["disable_cancel_input"]
        and info["require_artifact_selection"]
        and [v["code"] for v in info["ir"]["diagnostics"]]
        == ["cache-inventory-closed"],
        label,
    )
    base = [b, "verify", "pair.smv", "--timeout", "90"]
    result = invoke([*base, "--dynamic-reordering", "--log", "full.log"], d)
    (d / "full.json").write_bytes(result)
    rep = json.loads(result)
    require(
        rep["status"].startswith("completed-")
        and rep["initial_states_nonempty"]
        and rep["ctl_initial_states_nonempty"]
        and "No deadlock state exists" in (d / "full.log").read_text(),
        "domain",
    )
    questions = info["properties"]
    flags = {
        "saved": True,
        "saved_yes": True,
        "saved_no": True,
        "saved_same_initial": initial,
        "saved_branch": branch,
        "saved_stuck": False,
        "sent_branch": False,
    }
    for suffix, expected in flags.items():
        name = f"no_{prefix}_outcome_{suffix}"
        [v] = [
            item["value"]
            for item in rep["properties"]
            if item["expression"] == questions[name]
        ]
        require(v is (not expected), (label, name))
    for phase in ("saved", "sent"):
        name = f"no_{prefix}_outcome_{phase}_same_initial"
        [v] = [
            item["value"]
            for item in rep["properties"]
            if item["expression"] == questions[name]
        ]
        for forward in (False, True):
            stem = phase + ("-forward" if forward else "-skip")
            r = invoke(
                [
                    *base,
                    "--ctl-decision",
                    name,
                    *(["--ctl-forward"] if forward else []),
                    "--log",
                    stem + ".log",
                ],
                d,
            )
            (d / (stem + ".json")).write_bytes(r)
            a = json.loads(r)
            require(
                a["status"].startswith("completed-")
                and a["total"]
                and a["initial_states_nonempty"]
                and a["ctl_initial_states_nonempty"],
                (label, stem, "domain"),
            )
            require(
                a["model_sha256"] == sha(model)
                and a["map_sha256"] == sha(raw)
                and a["ctl_forward"] is forward
                and a["property"] == name
                and a["expression"] == questions[name]
                and type(v) is bool
                and a["formula_value"] is v,
                (label, stem, "mismatch"),
            )
    print(label, "same initial", initial, "same save", branch, flush=True)


def main(b):
    out = ROOT / "outputs"
    out.mkdir(exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="receipt-replay-", dir=out))
    print(d, flush=True)
    for trial in [*timing(), *serial()]:
        check(d, b, *trial)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(strict=True)
        if len(sys.argv) > 1
        else ROOT / "target/release/workflow-smv"
    )
