"""保存済み200リポジトリを，宣言された受渡しと共通実装の課題で分類する．workflowは実行しない．"""
import argparse
import collections
import copy
import hashlib
import json
import platform
import re
from pathlib import Path

import yaml


class WorkflowLoader(yaml.SafeLoader):
    # YAML 1.1のon/offをBooleanへ変えず，Actionsのイベント名を文字列で保持する．
    yaml_implicit_resolvers = {
        key: [(tag, pattern) for tag, pattern in values if tag != "tag:yaml.org,2002:bool"]
        for key, values in copy.deepcopy(yaml.SafeLoader.yaml_implicit_resolvers).items()
    }


WorkflowLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$"), list("tTfF"))

STORAGE = {
    "actions/upload-artifact": "artifact-upload",
    "actions/download-artifact": "artifact-download",
    "actions/upload-artifact/merge": "artifact-merge",
    "actions/cache": "cache-combined",
    "actions/cache/save": "cache-save",
    "actions/cache/restore": "cache-restore",
}
SETUP = {"actions/setup-node": "cache", "actions/setup-python": "cache",
         "actions/setup-java": "cache", "actions/setup-go": "cache",
         "actions/setup-dotnet": "cache", "ruby/setup-ruby": "bundler-cache"}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mapping(value):
    return value if isinstance(value, dict) else {}


def events(value):
    if isinstance(value, dict):
        return sorted(str(key) for key in value)
    if isinstance(value, list):
        return sorted(str(key) for key in value)
    return [value] if isinstance(value, str) else []


def matrix_kind(value):
    if "${{" not in str(value):
        return "static"
    if re.search(r"fromjson\s*\(\s*needs\.", str(value), re.I):
        return "needs-json"
    if re.search(r"fromjson\s*\(\s*inputs\.", str(value), re.I):
        return "inputs-json"
    return "other-expression"


def structure_group(features):
    artifact = any(f in features for f in ("artifact-upload", "artifact-download", "artifact-merge"))
    cache = any(f in features for f in ("cache-combined", "cache-save", "cache-restore"))
    if artifact and cache:
        return "ArtifactとCacheの両方を直接宣言"
    if cache:
        return "Cacheのみ直接宣言"
    if "artifact-download" in features:
        return "Artifactの取得を直接宣言"
    if artifact:
        return "Artifactの保存のみ直接宣言"
    return "公式の保存・取得を直接宣言しない"


def enabled_setup(action, inputs):
    value = inputs.get(SETUP.get(action))
    if action == "actions/setup-node":
        return value in ("npm", "yarn", "pnpm")
    if action == "actions/setup-python":
        return value in ("pip", "pipenv", "poetry")
    if action == "actions/setup-java":
        return value in ("maven", "gradle", "sbt") or str(inputs.get("cache-jdk")).lower() == "true"
    return str(value).lower() == "true"


def inspect_workflow(raw, registered):
    root = mapping(raw)
    result = {"events": events(root.get("on")), "features": [], "operations": [],
              "action_references": [], "job_count": 0}
    features = set()
    if "workflow_run" in result["events"]:
        features.add("workflow-run-trigger")
    for job_id, job in mapping(root.get("jobs")).items():
        job = mapping(job)
        result["job_count"] += 1
        if "uses" in job:
            features.add("local-reusable" if str(job["uses"]).startswith("./") else "external-reusable")
        matrix = mapping(job.get("strategy")).get("matrix")
        if matrix is not None:
            features.add("matrix-" + matrix_kind(matrix))
        permission = job.get("permissions", root.get("permissions"))
        if permission == "write-all" or "write" in mapping(permission).values():
            features.add("explicit-write-declaration")
        elif permission is None:
            features.add("permissions-unspecified")
        for step_id, step in enumerate(job.get("steps", []) or [], 1):
            step = mapping(step)
            if "run" in step:
                features.add("shell-present")
            reference = step.get("uses")
            if not isinstance(reference, str):
                continue
            action = reference.rsplit("@", 1)[0]
            result["action_references"].append(reference)
            inputs = mapping(step.get("with"))
            kind = STORAGE.get(action)
            if action in SETUP:
                features.add("setup-action-present")
                if enabled_setup(action, inputs):
                    features.add("setup-cache-explicit-enabled")
                elif SETUP[action] not in inputs:
                    features.add("setup-cache-default-unspecified")
                elif "${{" in str(inputs[SETUP[action]]):
                    features.add("setup-cache-expression")
            if not kind:
                continue
            features.add(kind)
            features.add("registered-storage-reference" if reference in registered else
                         "unregistered-storage-reference")
            dynamic = [str(key) for key, value in inputs.items() if "${{" in str(value)]
            if dynamic:
                features.add("storage-input-expression")
            if kind == "artifact-download":
                features.add("artifact-explicit-source" if "run-id" in inputs or "repository" in inputs
                             else "artifact-default-source")
                if any(key in inputs for key in ("pattern", "merge-multiple", "artifact-ids")):
                    features.add("artifact-selection-multiple-or-id")
                if "name" not in inputs:
                    features.add("artifact-download-without-name")
            path = str(inputs.get("path", ""))
            if "\n" in path.strip():
                features.add("storage-multiline-path")
            literal_path = re.sub(r"\$\{\{.*?\}\}", "", path, flags=re.S)
            if any(char in literal_path for char in "*?[{"):
                features.add("storage-glob-path")
            if "restore-keys" in inputs:
                features.add("cache-restore-keys")
            result["operations"].append({"job": str(job_id), "step": step_id, "uses": reference,
                                         "kind": kind, "registered": reference in registered,
                                         "dynamic_inputs": dynamic})
    kinds = {op["kind"] for op in result["operations"]}
    if {"artifact-upload", "artifact-download"} <= kinds:
        features.add("artifact-both-declarations-in-workflow")
    result["features"] = sorted(features)
    return result


def self_check():
    parsed = yaml.load("on: [pull_request]\njobs: {a: {permissions: {contents: write}}}", Loader=WorkflowLoader)
    assert inspect_workflow(parsed, set())["events"] == ["pull_request"]
    assert not enabled_setup("actions/setup-go", {"cache": False})
    assert enabled_setup("actions/setup-go", {"cache": "true"})
    assert not enabled_setup("actions/setup-node", {"cache": "${{ inputs.manager }}"})
    assert matrix_kind("${{ fromJSON(needs.plan.outputs.matrix) }}") == "needs-json"
    assert structure_group(["artifact-upload"]) == "Artifactの保存のみ直接宣言"
    raw = {"jobs": {"a": {"steps": [{"uses": "actions/upload-artifact@unreviewed"}]}}}
    found = inspect_workflow(raw, set())
    assert "unregistered-storage-reference" in found["features"]
    assert "artifact-both-declarations-in-workflow" not in found["features"]
    try:
        yaml.load("!!python/object/apply:os.system ['false']", Loader=WorkflowLoader)
    except yaml.constructor.ConstructorError:
        pass
    else:
        raise AssertionError("unsafe YAML tag accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("candidates", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False, parents=True)
    registered = set(json.loads(args.catalog.read_text())["references"])
    samples = [json.loads(line) for line in (args.sample / "snapshots.jsonl").read_text().splitlines()]
    candidates = [json.loads(line) for line in (args.candidates / "positives.jsonl").read_text().splitlines()]
    assert len(samples) == len(candidates) == 100
    repositories = [r["repository"].lower() for r in samples] + [r["repo"].lower() for r in candidates]
    assert len(set(repositories)) == 200
    cases, workflows, roots = [], [], []
    for cohort, entries in (("sample", samples), ("candidates", candidates)):
        for index, entry in enumerate(entries, 1):
            repo = entry["repository"] if cohort == "sample" else entry["repo"]
            directory = (args.sample / "yaml" / repo / entry["commit"] if cohort == "sample" else
                         args.candidates / "cases" / repo.replace("/", "+") / "source")
            paths = sorted(p for p in directory.iterdir() if p.suffix in (".yml", ".yaml"))
            if cohort == "sample":
                assert {p.name: sha256(p) for p in paths} == entry["workflow_sha256"]
            selected = ({p.name for p in paths} if cohort == "sample" else
                        {name for s in entry["scenarios"] if "historical" not in s["label"] and
                         s.get("outcome") == "checked" for name in s["inputs"]})
            assert selected <= {p.name for p in paths}
            case_id = ("OSS" if cohort == "sample" else "CAND") + f"{index:03}"
            case = {"case": case_id, "cohort": cohort, "repository": repo,
                    "commit": entry.get("commit"), "workflow_count": len(paths),
                    "selected_workflow_count": len(selected), "features": set(),
                    "all_saved_features": set(), "parse_errors": []}
            by_name = {}
            for path in paths:
                row = {"case": case_id, "repository": repo, "workflow": path.name,
                       "sha256": sha256(path), "selected_for_evaluation": path.name in selected}
                try:
                    raw = yaml.load(path.read_text(), Loader=WorkflowLoader)
                    if not isinstance(raw, dict):
                        raise ValueError("workflow root is not a mapping")
                    row.update(inspect_workflow(raw, registered))
                except (yaml.YAMLError, ValueError, TypeError, AttributeError) as error:
                    row["parse_error"] = str(error)
                    case["parse_errors"].append(path.name)
                if path.name in selected:
                    case["features"].update(row.get("features", []))
                case["all_saved_features"].update(row.get("features", []))
                workflows.append(row)
                by_name[path.name] = row
            if cohort == "candidates":
                for scenario in entry["scenarios"]:
                    if "historical" in scenario["label"] or scenario.get("outcome") != "checked":
                        continue
                    source = by_name[scenario["inputs"][0]]
                    roots.append({"case": case_id, "repository": repo, "scenario": scenario["label"],
                                  "root_workflow": source["workflow"], "events": source.get("events"),
                                  "declares_pull_request": None if "parse_error" in source else
                                  "pull_request" in source["events"]})
            case["features"] = sorted(case["features"])
            case["all_saved_features"] = sorted(case["all_saved_features"])
            case["structure_group"] = structure_group(case["features"])
            cases.append(case)
    summary = {"scope": "static declarations; no proven transfer, privilege, use or vulnerability",
               "python": platform.python_version(), "pyyaml": yaml.__version__,
               "script_sha256": sha256(Path(__file__)), "catalog_sha256": sha256(args.catalog),
               "sample_manifest_sha256": sha256(args.sample / "snapshots.jsonl"),
               "candidate_manifest_sha256": sha256(args.candidates / "positives.jsonl"),
               "workflows": len(workflows), "selected_workflows": sum(r["selected_for_evaluation"] for r in workflows),
               "parse_errors": sum("parse_error" in r for r in workflows), "cohorts": {},
               "all_saved_features": {}, "structure_groups": {}, "unregistered_storage": {}}
    for cohort in ("sample", "candidates"):
        rows = [r for r in cases if r["cohort"] == cohort]
        summary["cohorts"][cohort] = dict(collections.Counter(f for r in rows for f in r["features"]))
        summary["all_saved_features"][cohort] = dict(collections.Counter(f for r in rows for f in r["all_saved_features"]))
        summary["structure_groups"][cohort] = dict(collections.Counter(r["structure_group"] for r in rows))
        refs = collections.defaultdict(set)
        case_ids = {r["case"] for r in rows}
        for row in workflows:
            if row["case"] in case_ids and row["selected_for_evaluation"]:
                for op in row.get("operations", []):
                    if not op["registered"]:
                        refs[op["uses"]].add(row["case"])
        summary["unregistered_storage"][cohort] = dict(sorted(
            ((ref, len(ids)) for ref, ids in refs.items()), key=lambda item: (-item[1], item[0])))
    summary["candidate_root_event_checks"] = dict(collections.Counter(str(r["declares_pull_request"]) for r in roots))
    for name, rows in (("cases", cases), ("workflows", workflows), ("scenario-roots", roots)):
        (args.output / (name + ".jsonl")).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    labels = {"unregistered-storage-reference": "未登録の公式参照", "setup-cache-explicit-enabled": "setupのCache指定",
              "local-reusable": "ローカル再利用", "external-reusable": "外部再利用",
              "matrix-needs-json": "needs由来matrix", "matrix-inputs-json": "inputs由来matrix",
              "matrix-other-expression": "その他のmatrix式", "storage-input-expression": "保存・取得の入力式",
              "artifact-selection-multiple-or-id": "複数取得・ID指定", "permissions-unspecified": "権限未指定"}
    table = ["# 200ケースの宣言構造による分類\n",
             "OSSは固定commitの比較用100件，CANDは検出候補100件を表す．いずれも元manifest順の番号である．",
             "分類は評価に選ばれたYAMLの宣言から抽出した．同じ保存物の受渡し，実効write権限，危険性を判定した表ではない．",
             "候補群の元commitは未同定である．根拠となる各YAMLのSHA-256はworkflows.jsonlに保存した．\n",
             "| ケース | リポジトリ | 宣言された構造 | 実装確認に使う特徴 | 選択YAML数／保存YAML数 |",
             "| --- | --- | --- | --- | ---: |"]
    for row in cases:
        features = "，".join(label for feature, label in labels.items() if feature in row["features"]) or "上記の追加特徴なし"
        table.append(f'| {row["case"]} | {row["repository"]} | {row["structure_group"]} | {features} | '
                     f'{row["selected_workflow_count"]}／{row["workflow_count"]} |')
    (args.output / "cases.md").write_text("\n".join(table) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    self_check()
    main()
