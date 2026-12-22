"""Demonstrate control dependence on a job whose artifact is never selected."""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/provenance/v211"))
from prefix211 import extract
from test211 import PIN, encode, plan, require, save, sha, trial


def main():
    ref = plan()
    require(sha(encode(ref)) == PIN, "input registry")
    binary = ROOT / "target/release/workflow-smv"
    require(binary.is_file(), "cargo build --release --locked")
    outputs = ROOT / "outputs"
    outputs.mkdir(exist_ok=True)
    d = Path(tempfile.mkdtemp(dir=outputs, prefix="receipt-control-"))
    print(d)
    summary = {}
    table = [
        "|補助の名前|受信条件|Aが先|Bが先|同じ保存状態から受信とスキップの両方|",
        "|---|---|---|---|---|",
    ]
    for same in [0, 1]:
        for gate in ["success", "failure"]:
            k = f"NC-{same}-{gate}-1"
            r = ref[k]
            result = trial(d, binary, k, r, False)
            require("unknown" not in result, (k, result.get("unknown")))
            for order in ["free", "ab", "ba"]:
                obs = result[order]
                require(obs["answers"] == obs["coi"] == r["expected"][order], "answer")
            ans = result["free"]["answers"]
            require(
                not ans["loss"] and ans["stored"] and ans["retained"], "lost target"
            )

            def receipt(obs):
                return "復元" if obs["answers"]["received"] else "スキップ"

            table.append(
                "|"
                + "|".join(
                    [
                        "同じ" if same else "異なる",
                        "上流成功時" if gate == "success" else "上流失敗時",
                        receipt(result["ab"]),
                        receipt(result["ba"]),
                        "可能" if ans["mixed"] else "不可",
                    ]
                )
                + "|"
            )
            if ans["mixed"]:
                example = extract(d / k, r)
                result["prefix"] = example
                if not example["matched"]:
                    print(
                        k,
                        "CTLは両方可能．選ばれた2本の反例の先頭が異なるため実行列の一致は未確認．",
                    )
            summary[k] = result
    save(d / "example.json", summary)
    text = "\n".join(table) + "\n"
    print(text)
    (d / "report.md").write_text(text)
    require(text == Path(__file__).with_name("expected.md").read_text(), "report")


if __name__ == "__main__":
    main()
