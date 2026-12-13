"""Read-only status table. Run from the directory containing short/ and long/."""
import csv
import json
import sys
from pathlib import Path


def load(p):
    return json.loads(p.read_text())


def rows(run):
    records = {}
    for worker in (0, 1):
        root = run / f"slot{worker}/work"
        for key in load(root / "plan.json")["keys"]:
            path = root / key
            if key in records:
                raise ValueError("duplicate input")
            done = (path / "run.json").exists()
            a = (load(path / "run.json") if done else
                 load(path / "compiled.json") if (path / "compiled.json").exists() else {})
            progress = load(path / "progress.json") if (path / "progress.json").exists() and not done else {}
            solver = a.get("solver", {})
            state = a["verification"] if done else ("未完了" if path.exists() else "待機")
            bdd = a.get("bdd_samples") or []
            records[key] = [
                key, state, (solver.get("wall_s") if done else progress.get("seconds")),
                solver.get("sampled_peak_kib", progress.get("sampled_peak_kib")),
                solver.get("wait4_maxrss_kib"), a.get("last_marker", progress.get("last")),
                a.get("log2_upper"), a.get("reachable"), bdd[-1] if bdd else None,
                a.get("count_status"), a.get("compile", {}).get("wall_s"), a.get("jobs"),
                a.get("coverage"), a.get("answers", {}).get("privileged_untrusted_use"),
                a.get("answers", {}).get("possible_privileged_untrusted_use"),
                progress.get("unix")
            ]
    return [records[k] for k in sorted(records)]


if __name__ == "__main__":
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["入力", "判定工程", "秒（未完了は現在工程）", "観測最大KiB", "wait4最大KiB", "最終マーカー",
                "状態数上限のlog2", "到達状態数（表示値）", "最終BDDノード標本", "計数工程", "変換秒", "ジョブ数",
                "範囲", "明示利用の到達", "可能利用の到達", "直近観測UNIX秒"])
    for row in rows(Path(sys.argv[1])):
        w.writerow(["NA" if v is None else v for v in row])
