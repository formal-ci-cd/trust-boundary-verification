"""Five closed Artifact -> Cache contrasts. Execute only workflow-smv and NuSMV."""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from design import main as generate
from study import PIN, build, check, read, sha, solve, together

CASES = {
    "AC-0-forward-write": "受信した値を出力",
    "AC-0-constant-write": "受信した値を読み，定数を出力",
    "AC-0-replace-write": "同じ場所に作り直してから出力",
    "AC-0-forward-read": "書込み許可を外して値を出力",
    "AC-1-forward-write": "Artifactで別の実行に移る",
}


def assess(binary, d, solver):
    check(
        binary.is_file(), "workflow-smv がありません．cargo build --locked を先に実行してください．"
    )
    app = shutil.which("NuSMV")
    check(app, "NuSMV が PATH にありません．")
    generate(d / "inputs")
    f = d / "inputs/design.json"
    check(sha(f) == PIN, "設計が固定版と異なります．")
    rows = read(f)
    results = {}
    complete = True
    report = [
        "| 条件 | 全段成立 | 由来付き読取り | 出力差 | 出力差かつ書込み許可 |",
        "|---|---|---|---|---|",
    ]
    for key, label in CASES.items():
        word, cut, _, _ = key.split("-")
        root = d / key
        root.mkdir()
        row = rows[key]
        a, l = build(binary, root / "a", row["a"], word, int(cut), "left")
        b, r = build(binary, root / "b", row["b"], word, int(cut), "right")
        smv, names = together(a, b, row["output"])
        p = root / "test.smv"
        p.write_text(smv)
        result = solve(root, solver, names)
        answers = result.get("answers")
        expected = row["expect"] if cut == "0" else dict.fromkeys(names, False)
        values = ["未確定"] * 4
        if answers and answers["complete"]:
            check(not answers["outside"], "想定値の範囲外です．")
            values = [
                "あり" if answers[v] else "なし"
                for v in ("complete", "linked", "changed", "write_change")
            ]
        elif answers:
            values = ["なし", "前提不成立", "前提不成立", "前提不成立"]
        results[key] = {
            "left": l,
            "right": r,
            "combined": sha(p),
            "solver": result,
            "expected": expected,
        }
        complete &= answers == expected
        report.append("| " + " | ".join([label, *values]) + " |")
    doc = "\n".join(report) + "\n"
    (d / "summary.md").write_text(doc)
    (d / "results.json").write_text(
        json.dumps(
            {
                "cases": results,
                "compiler": sha(binary),
                "checker": sha(Path(app)),
                "expectations_met": complete,
            },
            indent=2,
        )
    )
    print(doc)
    print("出力先", d)
    check(
        complete, "未回答または期待との差があります．results.json と各例のログを確認してください．"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=Path("target/debug/workflow-smv"))
    parser.add_argument("--solver", choices=["bdd", "sat"], default="bdd")
    parser.add_argument("--destination", type=Path, default=Path("outputs"))
    args = parser.parse_args()
    args.destination.mkdir(exist_ok=True, parents=True)
    run = Path(tempfile.mkdtemp(prefix="relay-demo-", dir=args.destination))
    assess(args.compiler.resolve(), run, args.solver)
