"""固定済み200 repositoryのsetup-node使用YAMLを，同じ入力・条件で変更前後比較する．workflowは実行しない．"""
import argparse
import collections
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path
import recheck_risk100 as evaluation


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(work, selection=None):
    snapshots = {r["repository"]: r for r in map(json.loads, Path(
        "outputs/oss-sample-2026-12-01/snapshots.jsonl").read_text().splitlines())}
    classified = [json.loads(line) for line in Path(
        "outputs/case-classification-2026-12-02/final/workflows.jsonl").read_text().splitlines()]
    rows, tree, staged = [], {}, set()
    selected = ({(item["case"], item["workflow"]) for item in json.loads(selection.read_text())}
                if selection else None)
    for row in classified:
        matched = ((row["case"], row["workflow"]) in selected if selected is not None else any(
            ref.startswith("actions/setup-node@") for ref in row.get("action_references", [])))
        if not row["selected_for_evaluation"] or not matched:
            continue
        repo = row["repository"]
        root = (Path("outputs/oss-sample-2026-12-01/yaml") / repo / snapshots[repo]["commit"]
                if row["case"].startswith("OSS") else
                Path("outputs/risk100-2026-12-02/cases") / repo.replace("/", "+") / "source")
        target = work / "input" / row["case"] / row["workflow"]
        if row["case"] not in staged:
            staged.add(row["case"])
            # 選択YAMLだけをコピーすると，ローカル再利用workflowの原本を欠落させる．
            for companion in classified:
                if companion["case"] != row["case"]:
                    continue
                source = root / companion["workflow"]
                assert sha(source) == companion["sha256"], source
                dest = target.parent / source.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
                tree[str(dest.relative_to(work))] = sha(dest)
        rows.append({**row, "input": str(target.relative_to(work))})
    assert rows and len({r["input"] for r in rows}) == len(rows)
    if selected is not None:
        assert {(r["case"], r["workflow"]) for r in rows} == selected
    (work / "inputs.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    (work / "input-tree.json").write_text(json.dumps(tree, ensure_ascii=False, indent=2) + "\n")


def compile_one(binary, work, row, lane, seconds, source_arguments):
    dest = work / lane / row["case"] / row["workflow"]
    dest.mkdir(parents=True, exist_ok=False)
    model = dest / "model.smv"
    source = work / row["input"]
    assert sha(source) == row["sha256"], source
    command = [str(binary), "compile", str(source), *source_arguments, "--no-job-limit", "--output", str(model)]
    start = time.monotonic()
    with (dest / "compile.log").open("w") as log:
        try:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=seconds)
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "seconds": seconds}
    if result.returncode:
        return {"status": "compile-error", "exit_code": result.returncode}
    manifest = json.loads(Path(str(model) + ".map.json").read_text())
    # 注釈だけの変更と遷移本体の変更を区別する．同値性の証明としては用いない．
    body = "\n".join(line for line in model.read_text().splitlines() if not line.lstrip().startswith("--"))
    return {"status": "compiled", "seconds": round(time.monotonic() - start, 3),
            "smv_sha256": sha(model), "map_sha256": sha(Path(str(model) + ".map.json")),
            "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
            "objects": len(manifest["objects"]), "coverage": manifest["verdict"],
            "diagnostics": dict(collections.Counter(d["code"] for d in manifest["ir"]["diagnostics"]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--workflow-sources", type=Path)
    args = parser.parse_args()
    if args.prepare:
        args.work.mkdir(parents=True, exist_ok=False)
        prepare(args.work, args.selection)
        return
    if not args.before or not args.after or args.timeout <= 0:
        parser.error("--before / --afterと正のtimeoutが必要です")
    inputs = args.work / "inputs.json"
    input_tree = args.work / "input-tree.json"
    sources, source_arguments = evaluation.workflow_sources(args.workflow_sources)
    for relative, digest in json.loads(input_tree.read_text()).items():
        assert sha(args.work / relative) == digest, relative
    provenance = {"script_sha256": sha(Path(__file__)), "inputs_sha256": sha(inputs),
                  "source_loader_sha256": sha(Path(evaluation.__file__)),
                  "input_tree_sha256": sha(input_tree),
                  "external_workflow_sources": sources,
                  "binaries": {lane: sha(binary) for lane, binary in
                               (("before", args.before), ("after", args.after))},
                  "scope": "per-workflow compilation only; no solver verdict or ground truth"}
    # 途中結果も残すが，既存の比較結果を上書きして混ぜない．
    with (args.work / "provenance.json").open("x") as out:
        json.dump(provenance, out, indent=2)
    with (args.work / "results.jsonl").open("x") as out:
        for row in json.loads(inputs.read_text()):
            record = {"case": row["case"], "workflow": row["workflow"], "sha256": row["sha256"]}
            for lane, binary in (("before", args.before), ("after", args.after)):
                record[lane] = compile_one(binary, args.work, row, lane, args.timeout, source_arguments)
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
