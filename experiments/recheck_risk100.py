"""固定済みOSS比較用群・候補群を，共通のコンパイラとNuSMVで評価する．"""
import argparse
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROPS = ("transfer", "untrusted_saved", "untrusted_transfer",
         "privileged_untrusted_download", "untrusted_use", "privileged_untrusted_use",
         "possible_privileged_untrusted_use")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def workflow_sources(manifest):
    """外部原本の参照とhashを両評価器で同じ規則で検査する．"""
    sources, arguments = [], []
    if manifest:
        sources = json.loads(manifest.read_text())
        assert len({item["reference"] for item in sources}) == len(sources)
        for item in sources:
            path = (manifest.parent / item["path"]).resolve()
            assert path.is_file() and sha256(path) == item["sha256"], path
            arguments.extend(["--workflow-source", f"{item['reference']}={path}"])
    return sources, arguments


def run(arguments, log, seconds):
    with log.open("w") as output:
        try:
            return subprocess.run(list(map(str, arguments)), stdin=subprocess.DEVNULL,
                                  stdout=output, stderr=subprocess.STDOUT,
                                  timeout=seconds, check=False).returncode
        except subprocess.TimeoutExpired:
            return 124


def bmc_result(text):
    # 初期集合が空，または初期集合の確認が未完了なら，性質のtrueを採用しない．
    nonempty = bool(re.search(r"invariant\s+FALSE\s+is false\b", text))
    found = dict(re.findall(r"invariant\s+!(\w+)\s+is (true|false)\b", text))
    properties = {
        name: ("unreachable" if found[name] == "true" else "reachable")
        if nonempty and name in found else "undecided" for name in PROPS
    }
    failed = bool(re.search(r"(?im)^(?:\*\*\*\s*)?error|cannot assign value|syntax error", text))
    if failed:
        properties = dict.fromkeys(PROPS, "undecided")
    return {"initial_states_nonempty": nonempty, "properties": properties,
            "verification_error": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--nusmv", required=True, type=Path)
    parser.add_argument("--workers", default=4, type=int)
    parser.add_argument("--seconds", default=20, type=int)
    parser.add_argument("--depth", default=24, type=int)
    parser.add_argument("--repository-visibility", choices=("public", "private", "internal"))
    parser.add_argument("--cohort", choices=("candidates", "sample"), default="candidates")
    parser.add_argument("--workflow-sources", type=Path)
    args = parser.parse_args()
    if min(args.workers, args.seconds, args.depth) < 1:
        parser.error("workers・seconds・depthは1以上にしてください")
    args.dataset = args.dataset.resolve()
    args.output = args.output.resolve()
    args.compiler = args.compiler.resolve()
    args.nusmv = args.nusmv.resolve()
    sources, source_arguments = workflow_sources(args.workflow_sources)
    args.output.mkdir(exist_ok=False)
    dataset_manifest = args.dataset / ("snapshots.jsonl" if args.cohort == "sample" else "positives.jsonl")
    records = [json.loads(line) for line in dataset_manifest.read_text().splitlines()]
    if args.cohort == "sample":
        records = [{**row, "repo": row["repository"], "scenarios": [{
            "label": "all-frozen-workflows", "outcome": "checked",
            "inputs": sorted(row["workflow_sha256"]), "default_write": None,
        }]} for row in records]
    assert len(records) == len({row["repo"] for row in records}) == 100
    tasks = []
    for row in records:
        for scenario in row["scenarios"]:
            if "historical" in scenario["label"] or scenario.get("outcome") != "checked":
                continue
            # 公開repositoryでは実際に選べないwrite token提供条件を比較へ混ぜない．
            for send_write in ((False,) if args.repository_visibility == "public" else (False, True)):
                tasks.append((row, scenario, send_write))
    provenance = {
        "compiler_sha256": sha256(args.compiler), "nusmv_sha256": sha256(args.nusmv),
        "harness_sha256": sha256(Path(__file__)),
        "dataset_manifest_sha256": sha256(dataset_manifest), "cohort": args.cohort,
        "cases": 100, "comparisons": len(tasks),
        "root_event": "pull_request" if args.cohort == "candidates" else None,
        "root_fork": True if args.cohort == "candidates" else None,
        "policy": "github-current-2026-11-14", "depth": args.depth, "seconds": args.seconds,
        "repository_visibility": args.repository_visibility,
        "external_workflow_sources": sources,
        "memory_limit": None,
        "other_run_conditions": "unfixed; inspect model external_conditions",
    }
    (args.output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")

    def check(task):
        record, scenario, send_write = task
        repository = record["repo"]
        name = repository.replace("/", "+")
        work = args.output / name / (scenario["label"] + ("-send-write" if send_write else "-read-only-fork"))
        work.mkdir(parents=True)
        source = (args.dataset / "yaml" / repository / record["commit"] if args.cohort == "sample"
                  else args.dataset / "cases" / name / "source")
        inputs = [source / filename for filename in scenario["inputs"]]
        assert all(path.parent == source and path.is_file() for path in inputs)
        row = {
            "repository": repository, "scenario": scenario["label"], "send_write_tokens": send_write,
            "repository_default_write": scenario["default_write"],
            "repository_visibility": args.repository_visibility,
            "inputs_sha256": {path.name: sha256(path) for path in inputs},
            "input_order": scenario["inputs"],
            "input_tree_sha256": {path.name: sha256(path) for path in sorted(source.iterdir()) if path.is_file()},
            "properties": dict.fromkeys(PROPS, "undecided"),
        }
        if args.cohort == "sample":
            assert row["input_tree_sha256"] == record["workflow_sha256"], source
        model = work / "model.smv"
        visibility = (["--repository-visibility", args.repository_visibility]
                      if args.repository_visibility else [])
        root_conditions = (["--run", "run0", "--event", "pull_request", "--fork", "true"]
                           if args.cohort == "candidates" else [])
        defaults = (["--repository-default-write", str(scenario["default_write"]).lower()]
                    if scenario["default_write"] is not None else [])
        code = run([args.compiler, "compile", *inputs, *visibility, *source_arguments, "--output", model, "--no-job-limit",
                    *root_conditions, *defaults,
                    "--send-write-tokens", str(send_write).lower()],
                   work / "compile.log", 180)
        row["compile_exit_code"] = code
        if code:
            row["status"] = "compile-timeout" if code == 124 else "compile-failed"
        else:
            manifest = json.loads(model.with_suffix(".smv.map.json").read_text())
            row.update(model_sha256=sha256(model), diagnostics=manifest["ir"]["diagnostics"])
            body = "\n".join(line for line in model.read_text().splitlines() if not line.startswith("CTLSPEC"))
            probe = work / "probe.smv"
            probe.write_text(body + "\nINVARSPEC FALSE;\n" +
                             "".join(f"INVARSPEC !{name};\n" for name in PROPS))
            script = work / "commands"
            script.write_text(f'read_model -i "{probe}"\ngo_bmc\n'
                              f"check_invar_bmc_inc -a zigzag -k {args.depth}\nquit\n")
            code = run([args.nusmv, "-source", script], work / "nusmv.log", args.seconds)
            text = (work / "nusmv.log").read_text(errors="replace")
            parsed = bmc_result(text)
            if code not in (0, 124):
                parsed["properties"] = dict.fromkeys(PROPS, "undecided")
            row.update(parsed)
            row.update(status="verification-failed" if parsed["verification_error"] else
                       "timeout" if code == 124 else "checked" if code == 0 else "verification-failed",
                       verification_exit_code=code, probe_sha256=sha256(probe))
        (work / "result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        return row

    with ThreadPoolExecutor(args.workers) as pool, (args.output / "results.jsonl").open("w") as output:
        for count, result in enumerate(pool.map(check, tasks), 1):
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
            output.flush()
            if count % 20 == 0:
                print(f"{count}/{len(tasks)}", flush=True)
    (args.output / "completed.json").write_text(json.dumps({"comparisons": len(tasks)}) + "\n")


if __name__ == "__main__":
    # 読取りが未決だった実行を安全扱いせず，初期状態がある場合だけ証明を採用する．
    assert bmc_result("-- invariant !transfer is true")["properties"]["transfer"] == "undecided"
    assert bmc_result("-- invariant FALSE is false\n-- invariant !transfer is true")["properties"]["transfer"] == "unreachable"
    assert bmc_result("-- invariant FALSE is false\n-- invariant !transfer is true\nERROR: invalid model")["properties"]["transfer"] == "undecided"
    assert bmc_result("-- invariant FALSE is false\n-- invariant !transfer is false")["properties"]["transfer"] == "reachable"
    main()
