"""Replay only synthetic region cases. The input workflow steps are never executed."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v539"))
from design539 import encode, ensure, inputs, sha
from score539 import load

CASES = [
    "dist/",
    "dist",
    "dist/*.txt",
    "dist/?.txt",
    "dist/[ab].txt",
    "dist/?*.txt",
    "dist/**/?.txt",
    "dist/**",
]
PROBES = [
    "pr_object_restored",
    "pr_artifact_boundary",
    "pr_unnamed_artifact_restored",
    "pr_unnamed_artifact_boundary",
]


def fixture(pattern):
    y = inputs("once", "either", True, True, True, True)
    y["source.yml"] = (
        y["source.yml"]
        .replace(b"echo alpha > note.txt", b"make build")
        .replace(b"path: note.txt", f'path: "{pattern}"'.encode())
    )
    y["settings.json"] = encode(
        {**json.loads(y["settings.json"]), "assume_upload_input": True}
    )
    return y


def measure(dest, b, y):
    dest.mkdir()
    for k, v in y.items():
        (dest / k).write_bytes(v)
    subprocess.run(
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=dest,
        check=True,
        capture_output=True,
    )
    m = load(dest / "pair.smv.map.json")
    ensure(
        not m["members"]
        and "artifact-region-unexpressed"
        in {d["code"] for d in m["ir"]["diagnostics"]},
        "individual name",
    )
    pair = m["run_pair"]
    ensure(
        pair["without_named_member"] == pair["object_receipts"] == ["object_receipt_0"],
        "receipt",
    )
    expressions = pair.get("assumed_artifact_regions", {})
    if expressions:
        ensure(
            set(expressions) == {"object_receipt_0"}
            and expressions["object_receipt_0"]
            and set(expressions["object_receipt_0"]) <= m["variables"].keys(),
            "presence terms",
        )
    with (dest / "result.json").open("xb") as out:
        subprocess.run(
            [
                b,
                "verify",
                "pair.smv",
                "--timeout",
                "30",
                "--log",
                "solver.log",
                "--answers-only",
            ],
            cwd=dest,
            check=True,
            stdout=out,
        )
    result = load(dest / "result.json")
    ensure(
        result["status"] == "completed-with-unknown-coverage"
        and result["exit_code"] == 0
        and result["initial_states_nonempty"]
        is result["ctl_initial_states_nonempty"]
        is True
        and "No deadlock state exists" in (dest / "solver.log").read_text(),
        "verification",
    )
    vals = {p["expression"]: p["value"] for p in result["properties"]}
    ensure(
        len(vals) == len(result["properties"])
        and all(type(v) is bool for v in vals.values()),
        "answers",
    )
    keys = PROBES if expressions else PROBES[:2]
    return {
        "model": sha((dest / "pair.smv").read_bytes()),
        "region": expressions,
        "reach": {k: not vals["AG !" + k] for k in keys},
    }


def compare(root, old, new):
    root.mkdir()
    result = {
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "before": sha(old.read_bytes()),
        "after": sha(new.read_bytes()),
        "rows": {},
    }
    for i, pattern in enumerate(CASES):
        y = fixture(pattern)
        row = {"inputs": {n: sha(v) for n, v in y.items()}}
        for version, b in (("old", old), ("new", new)):
            row[version] = measure(root / f"{i}-{version}", b, y)
        result["rows"][pattern] = row
    check(result)
    (root / "summary.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n"
    )


def check(result):
    ensure(set(result["rows"]) == set(CASES), "cohort")
    for pattern, row in result["rows"].items():
        ensure(
            row["inputs"] == {k: sha(v) for k, v in fixture(pattern).items()}, "inputs"
        )
        previous = "?" not in pattern and "[" not in pattern
        ensure(
            row["old"]["reach"] == dict.fromkeys(PROBES[:2], previous)
            and not row["old"]["region"],
            pattern,
        )
        ensure(
            row["new"]["reach"] == dict.fromkeys(PROBES, True) and row["new"]["region"],
            pattern,
        )
    print(
        "8 unnamed controls; 4 previously unreachable, 8 now admitted. No named members."
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        compare(*[Path(k).resolve() for k in sys.argv[1:]])
    else:
        check(load(D / "summary.json"))
