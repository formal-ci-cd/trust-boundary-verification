"""既存のDocker環境から回帰テストと固定入力の評価を実行する．"""
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

OUTPUT = Path("outputs/rust")
PINNED = {
    "analytics-agent.yml": "c2dff8f7bb856fcb63ccdbce4015c9c6b20b20d6fb557607409be26cd4f4d229",
    "unity-builder-mac.yml": "408b7e2409dc346d7e4d808d5df4d3457ebfc0522ede1e533e37f103bc08c5cf",
}


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def compile_model(cli, work, inputs, *options):
    work.mkdir()
    model = work / "model.smv"
    run(cli, "compile", *inputs, *options, "--output", model)
    sidecar = model.with_suffix(".smv.map.json")
    return model, sidecar, json.loads(sidecar.read_text())


def analytics(cli, work, snapshot):
    model, sidecar, manifest = compile_model(cli, work, [snapshot])
    # jobとstepをIRで特定し，他jobの取得成功で代用しない．
    [(job_index, job)] = [
        (index, job)
        for index, job in enumerate(manifest["ir"]["jobs"])
        if job["id"] == "github-release"
    ]
    [(step_index, _)] = [
        (index, step)
        for index, step in enumerate(job["steps"])
        if any(op["kind"] == "Download" and op["name"] == "dist" for op in step["operations"])
    ]
    require(job["permissions"].get("contents") == "write", "analytics-agent: release jobのwrite権限が不一致")
    success = "success".encode().hex()
    expression = f"AG !(outcome_j{job_index}_s{step_index} = v{success})"
    with model.open("a") as out:
        out.write(f"\nCTLSPEC NAME release_download := {expression};\n")
    manifest["properties"]["release_download"] = expression
    sidecar.write_text(json.dumps(manifest, ensure_ascii=False))
    result = work / "result.json"
    with result.open("w") as out:
        run(cli, "verify", model, "--log", work / "check.log", "--timeout", "45", stdout=out)
    checked = json.loads(result.read_text())
    props = {p["expression"]: p["value"] for p in checked["properties"]}
    require(checked["status"] == "completed-with-unknown-coverage", str(result))
    require(props.get(expression) is False, "analytics-agent: release jobの取得に到達しない")
    for name in ("untrusted_transfer", "privileged_untrusted_use", "possible_privileged_untrusted_use"):
        require(props.get(f"AG !{name}") is True, f"analytics-agent: 想定外の結果 {name}")
    return {
        "transfer": "reachable",
        "untrusted_transfer_in_model": "unreachable",
        "privileged_untrusted_use_in_model": "unreachable",
        "coverage": manifest["verdict"],
        "real_workflow_security": "unknown",
        "verification": str(result),
    }


def unity(cli, work, snapshot):
    model, _, manifest = compile_model(cli, work, [snapshot, snapshot], "--scenario",
                                       work.parent / "unity-scenario.json")
    # 既存の24遷移までの検査を使い，実際に選ばれたobjectを反例とIRの両方で確認する．
    probe = work / "transfer.smv"
    probe.write_text("\n".join(line for line in model.read_text().splitlines()
                               if not line.startswith("CTLSPEC ")) + "\nINVARSPEC !transfer;\n")
    commands = work / "transfer.nusmv"
    commands.write_text(f"read_model -i {probe}\ngo_bmc\nbmc_pick_state -r\n"
                        "check_invar_bmc_inc -a zigzag -k 24\nquit\n")
    log = work / "transfer.log"
    with log.open("w") as out:
        run("timeout", "-k", "5", "90", "NuSMV", "-source", commands, stdout=out, stderr=subprocess.STDOUT)
    trace = log.read_text()
    require(re.search(r"^-- invariant !transfer\s+is false", trace, re.M), str(log))
    before_transfer, reached, _ = trace.partition("\n    transfer = TRUE")
    require(reached, "unity-builder: 反例に転送の成立がない")
    # 転送が成立した状態で成功した復元から，対応する選択入力に戻る．
    transfer_state = before_transfer.rsplit("  -> State: ", 1)[-1]
    exact_hits = re.findall(r"^    cache_hit_j(\d+)_s(\d+) = v74727565\s*$", transfer_state, re.M)
    require(len(exact_hits) == 1, "unity-builder: 転送時の完全一致復元を特定できない")
    job_index, step_index = map(int, exact_hits[0])
    choices = re.findall(rf"^    choice_j{job_index}_s{step_index} = ([1-9]\d*)\s*$",
                         before_transfer, re.M)
    require(choices, "unity-builder: 復元の選択入力が反例にない")
    selection = int(choices[-1])
    jobs = manifest["ir"]["jobs"]
    restored = jobs[job_index]
    obj = manifest["objects"][selection - 1]
    saved = jobs[obj["job"]]
    require(obj["cache"] and (saved["run"], restored["run"]) == (0, 1)
            and saved["matrix"] == restored["matrix"]
            and f"\n    {obj['id']} = TRUE" in before_transfer,
            "unity-builder: 別runの同じ構成からの完全一致復元を確認できない")
    require("untrusted_transfer = TRUE" not in trace, "unity-builder: 2回のpushで未信頼転送を観測")
    return {
        "transfer": "reachable",
        "source_run": saved["run"],
        "destination_run": restored["run"],
        "untrusted_transfer_in_witness": False,
        "coverage": manifest["verdict"],
        "real_workflow_security": "unknown",
        "verification": str(log),
    }


def fixed(cli, work, baseline, selected):
    with (baseline / "results-68.tsv").open() as source:
        expected = {row["id"]: row for row in csv.DictReader(source, delimiter="\t")}
    require(not selected or all(case in expected for case in selected), "固定評価にない構成番号")
    summary = {}
    for case_id in selected or expected:
        case = baseline / "cases" / case_id
        inputs = [case / name for name in (case / "workflow-order.txt").read_text().splitlines()]
        case_work = work / case_id
        model, _, _ = compile_model(cli, case_work, inputs, "--scenario", case / "old-scenario.json")
        result = case_work / "result.json"
        with result.open("w") as out:
            run(cli, "verify", model, "--log", case_work / "check.log", "--timeout", "300", stdout=out)
        checked = json.loads(result.read_text())
        row = expected[case_id]
        observations = {
            prop["expression"].removeprefix("AG !"): "unreachable" if prop["value"] else "reachable"
            for prop in checked["properties"]
        }
        expected_properties = {
            name: value for name, value in row.items() if value in ("reachable", "unreachable")
        }
        summary[case_id] = {
            "status": checked["status"],
            "matches_baseline": checked["status"] == row["status"] and observations == expected_properties,
            "verification": str(result),
        }
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", choices=["controls", "oss", "fixed"])
    parser.add_argument("inputs", nargs="*", metavar="snapshot-directory-or-case-id")
    args = parser.parse_args()
    if args.suite == "controls":
        require(not args.inputs, "controlsに入力の指定は不要")
        run("cargo", "test", "--locked", "--offline")
        return
    baseline = OUTPUT / "fixed-evaluation-53f3550"
    if args.suite == "fixed":
        require((baseline / "results-68.tsv").is_file() and (baseline / "cases").is_dir(),
                f"固定68構成の保存済み入力・期待値がない: {baseline}")
    else:
        require(len(args.inputs) == 1, "ossには固定YAMLを置いたdirectoryを1つ指定する")
        snapshots = Path(args.inputs[0])
        for name, digest in PINNED.items():
            path = snapshots / name
            require(path.is_file(), f"固定YAMLが見つからない: {path}")
            require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"ハッシュ不一致: {path}")

    run("cargo", "build", "--locked", "--offline")
    cli = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "debug/workflow-smv"
    OUTPUT.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="evaluation-", dir=OUTPUT))
    print(f"出力先: {work}", flush=True)
    revision = run("git", "rev-parse", "HEAD", capture_output=True).stdout
    (work / "revision.txt").write_text(revision)
    if args.suite == "fixed":
        summary = fixed(cli, work, baseline, args.inputs)
    else:
        scenario = {"operation_outcome": True, "runs": [
            {"run": f"run{index}", "event": "push", "base_branch": "main",
             "head_branch": "main", "default_branch": "main"} | extra
            for index, extra in enumerate(({}, {"workflow_present": True}))
        ]}
        (work / "unity-scenario.json").write_text(json.dumps(scenario) + "\n")
        summary = {
            "analytics-agent": analytics(cli, work / "analytics-agent", snapshots / "analytics-agent.yml"),
            "unity-builder": unity(cli, work / "unity-builder", snapshots / "unity-builder-mac.yml"),
        }
    (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if args.suite == "fixed":
        require(all(row["matches_baseline"] for row in summary.values()),
                f"固定評価の判定が基準と異なる: {work / 'summary.json'}")


if __name__ == "__main__":
    main()
