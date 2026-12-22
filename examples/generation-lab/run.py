"""Show which synthetic generation was restored; never run an actual workflow."""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "experiments/provenance"
sys.path[:0] = [str(V / "v181"), str(V / "v193"), str(V / "v165")]
from design181 import digest, dump, generate, need
from panel import read
from reference import files
from trace165 import witness


def samples():
    for name, gate, write in [
        ("either", "either", False),
        ("success", "success", False),
        ("privileged", "either", True),
    ]:
        yield name, generate("topic", False, gate, write, "free"), False
    for split in (False, True):
        yield ("two-phases" if split else "atomic"), files("NKN", "success"), split


def checked(b, d, name, parts, split):
    d.mkdir()
    for n, blob in parts.items():
        (d / n).write_bytes(blob)
    commands = [
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "generations",
            "--output",
            "pair.smv",
        ]
        + (["--split-artifact-overwrite"] if split else []),
        [
            str(b),
            "verify",
            "model.smv",
            "--log",
            "verify.log",
            "--dynamic-reordering",
            "--no-forward",
            "--timeout",
            "60",
        ],
    ]
    dump(d / "commands.json", commands)
    with (d / "compile.log").open("xb") as log:
        subprocess.run(
            commands[0],
            cwd=d,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=60,
        )
    # The preserved raw model still includes cancellation. The displayed
    # results use the explicit no-cancellation premise for both runs.
    raw = (d / "pair.smv").read_bytes()
    (d / "model.smv").write_bytes(raw + b"\nTRANS cancel_job = 0\n")
    shutil.copyfile(d / "pair.smv.map.json", d / "model.smv.map.json")
    meta = read((d / "model.smv.map.json").read_bytes())
    with (d / "verify.json").open("xb") as out, (d / "stderr.log").open("xb") as err:
        subprocess.run(
            commands[1], cwd=d, stdout=out, stderr=err, check=True, timeout=90
        )
    result = read((d / "verify.json").read_bytes())
    log, _, summary = (
        (d / "verify.log").read_text().rpartition("--- verification summary ---")
    )
    need(result == read(summary) and "No deadlock state exists" in log, "verification")
    need(
        result["exit_code"] == 0
        and result["initial_states_nonempty"]
        and result["ctl_initial_states_nonempty"]
        and result["status"].startswith("completed-"),
        "domain",
    )
    codes = [x["code"] for x in meta["ir"]["diagnostics"]]
    need(codes == ["cache-inventory-closed"], "unexpected coverage")
    answers = {v["expression"]: v["value"] for v in result["properties"]}
    need(
        len(answers) == len(result["properties"]) == len(meta["properties"])
        and set(meta["properties"].values()) == answers.keys(),
        "formula inventory",
    )

    def reached(key):
        return not answers[meta["properties"][key]]

    blocks = {}
    for block in re.split(r"(?m)^-- specification ", log)[1:]:
        expr, _, value = block.splitlines()[0].rpartition(" is ")
        if value.strip() == "false":
            blocks[expr.strip()] = block
    q = meta["run_pair"]["artifact_queries"]
    jobs = meta["ir"]["jobs"]
    rows = []
    for obj in meta["objects"]:
        oid = obj["id"]
        [receipt] = [r for r in meta["object_receipts"] if r["object"] == oid]
        rkey = receipt["received"]
        origin = jobs[obj["job"]]["steps"][obj["step"]]["source"]
        sink = jobs[receipt["job"]]["steps"][receipt["step"]]["source"]
        row = {
            "source": origin,
            "receiver": sink,
            "id": oid,
            "P1": reached("no_" + q["saves"][oid]),
        }
        for prop, table in [("P2", "restored"), ("P2w", "writable")]:
            key = "no_" + q[table][rkey]
            row[prop] = reached(key)
            if row[prop]:
                expr = meta["properties"][key]
                [hit] = witness(blocks[expr], meta, "write" if prop == "P2w" else "p2")
                need(hit[1] == oid, "wrong generation")
                row[prop + "_steps"] = hit[2:]
        need(row["P1"] >= row["P2"] >= row["P2w"], "implication")
        rows.append(row)
    choice = None
    if q["branches"]:
        [branch] = q["branches"]
        need(reached("no_" + branch["checkpoint"]), "unreachable checkpoint")
        need(not reached("no_" + branch["together"]), "not exclusive")
        choice = reached(branch["no_branch_property"])
    return {
        "name": name,
        "split": split,
        "P2b": choice,
        "rows": rows,
        "status": result["status"],
        "diagnostics": codes,
        "hashes": {f.name: digest(f.read_bytes()) for f in d.iterdir()},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--binary", type=Path, default=ROOT / "target/release/workflow-smv")
    arg = ap.parse_args()
    if not arg.binary.is_file() or not shutil.which("NuSMV"):
        raise SystemExit("cargo build --release --locked と，PATH上のNuSMVが必要です．")
    parent = ROOT / "outputs"
    parent.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="generation-lab-", dir=parent))
    print("出力先", root, flush=True)
    observations = {}
    for k, parts, split in samples():
        observations[k] = checked(arg.binary.resolve(), root / k, k, parts, split)
    dump(root / "report.json", observations)
    table = [
        "|設定|保存できる世代 P1|復元できる世代 P2|書込み権限付き P2w|保存直後に分岐 P2b|",
        "|---|---|---|---|---|",
    ]
    for k, label in [
        ("either", "上流の成否不問"),
        ("success", "上流成功時だけ"),
        ("privileged", "成否不問・書込み可"),
        ("atomic", "並列・一括"),
        ("two-phases", "並列・分離"),
    ]:
        result = observations[k]
        names = ["旧", "新"] if len(result["rows"]) == 2 else ["A", "B", "C"]
        values = [
            "・".join(n for n, row in zip(names, result["rows"], strict=True) if row[t])
            or "なし"
            for t in ["P1", "P2", "P2w"]
        ]
        table.append(
            "|"
            + "|".join(
                [
                    label,
                    *values,
                    {True: "可能", False: "不可能", None: "対象外"}[result["P2b"]],
                ]
            )
            + "|"
        )
    note = "合成例限定．外部fork，通常操作成功，候補があれば取得，取消しなし．初期Cache空を仮定した診断を保持．各世代の列は別々の実行を含む．"
    output = "\n".join([*table, "", note, ""])
    (root / "report.md").write_text(output)
    print(output)
    need(
        output == Path(__file__).with_name("expected.md").read_text(),
        "summary mismatch",
    )


if __name__ == "__main__":
    main()
