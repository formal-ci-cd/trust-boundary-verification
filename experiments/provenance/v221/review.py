"""Prepare a blank review sheet. No verdicts, reasons or model outputs are exported."""

import csv
import io
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
PIN = "0caa2bcf8b6ac78448c00662749057b0f3dddeb90d739373c8dd103beee44937"
HEAD = [
    "識別子",
    "入力の充足",
    "保存",
    "復元",
    "権限付き復元",
    "根拠にした箇所と理由",
    "追加で必要な前提",
]
ALLOWED = [{"足りる", "不足", "保留"}] + [{"可", "不可", "保留"}] * 3


def require(b, msg):
    if not b:
        raise ValueError(msg)


def load():
    raw = (P.parent / "v186/cases.json").read_bytes()
    require(sha256(raw).hexdigest() == PIN, "input")
    data = json.loads(raw)
    rows = {}
    for r in data["cases"]:
        # Sort using only the two inputs and the question, never the label.
        record = {k: r[k] for k in ("source_yaml", "receiver_yaml", "target")}
        key = sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[:10]
        require(key not in rows, "duplicate")
        rows[key] = (r["id"], record)
    require(len(rows) == 20, "case count")
    return data["assumptions"], dict(sorted(rows.items()))


def render():
    rules, rows = load()
    intro = """# 外部PRの生成物は指定した受信処理に届くか

以下は実行しない教材用のYAMLである．1組ずつ，指定した保存位置で作る世代に限って考える．同じ名前の別の世代とは区別する．許可された受渡しかどうか，悪用できるかどうかは採点しない．

## 回答方法

同じフォルダの回答票に記入する．入力の充足には「足りる」「不足」「保留」のいずれかを，次の3問には「可」「不可」「保留」を記入する．

1. 保存．指定した生成jobとstepでその世代を保存できる実行があるか．
2. 復元．その保存に成功した実行に続き，指定した受信jobとstepで，その世代を取得できる実行があるか．
3. 権限付き復元．上記の取得時に受信jobにcontentsの書込み権限がある実行があるか．

「不可」は想定した全ての場合で該当経路を否定できるときだけ選ぶ．必要な定義や前提がなく判断できない問いは「保留」とし，何が欠けているかも記入する．同じ入力でも，保存だけ判断できる場合がある．処理を実行せず，根拠にしたファイルのjob，step，条件を簡潔に記入する．回答を確定する前に，他の回答や検査結果は参照しない．

## 共通の前提

"""
    intro += "\n".join(f"- {x}" for x in rules)
    intro += "\n\n上記の受信に関する前提は，入力された上流と受信定義の関連が確認できた場合に適用する．記載のない上流を任意の入力に置き換えない．\n"
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEAD)
    parts = [intro]
    for k, (_, r) in rows.items():
        a = r["target"]["source"]
        b = r["target"]["receiver"]
        parts.append(f"""## {k}

問いの対象は，生成側の {a["job"]} の第{a["step_index"] + 1} step で保存する世代と，受信側の {b["job"]} の第{b["step_index"] + 1} step．番号は各jobの最初を1とする．

生成側

~~~yaml
{r["source_yaml"].rstrip()}
~~~

受信側

~~~yaml
{r["receiver_yaml"].rstrip()}
~~~
""")
        writer.writerow([k] + [""] * 6)
    return {
        "問題.md": "\n".join(parts).encode(),
        "回答票.csv": out.getvalue().encode("utf-8-sig"),
    }


def parse(text, blank=False):
    head, *items = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    require(head == HEAD and len(items) == 20, "列名または行数")
    rows = {}
    for row in items:
        require(len(row) == len(head) and row[0] not in rows, "識別子重複または列数")
        k = row[0]
        rows[k] = row[1:5]
        if blank:
            require(not any(row[1:]), "回答混入")
            continue
        require(
            all(x in permitted for x, permitted in zip(row[1:5], ALLOWED, strict=True)),
            k + " 形式",
        )
        require(row[5].strip(), k + " 根拠")
        if row[1] != "足りる" or "保留" in row[2:5]:
            require(row[6].strip(), k + " 前提")
        if row[4] == "可":
            require(row[2:4] == ["可", "可"], k + " 権限付き復元の前提")
        if row[3] == "可":
            require(row[2] == "可", k + " 復元の前提")
    require(rows.keys() == load()[1].keys(), "入力集合")
    return rows


def compare(a, b):
    return {
        field: dict(
            Counter(
                "不一致"
                if a[k][i] != b[k][i]
                else "ともに保留"
                if a[k][i] == "保留"
                else "同じ判断"
                for k in a
            )
        )
        for i, field in enumerate(HEAD[1:5])
    }


def main():
    action = sys.argv[1]
    if action == "prepare":
        d = Path(sys.argv[2])
        d.mkdir()
        for k, blob in render().items():
            with (d / k).open("xb") as f:
                f.write(blob)
    if action in ("prepare", "audit"):
        d = Path(sys.argv[2])
        require(set(render()) == {p.name for p in d.iterdir()}, "unexpected files")
        for k, data in render().items():
            require(data == (d / k).read_bytes(), "input changed")
        print(len(parse((d / "回答票.csv").read_text(), True)), "blank rows")
    elif action == "compare":
        require(len(sys.argv) == 4, "two response files")
        print(compare(*(parse(Path(x).read_text()) for x in sys.argv[2:])))
    elif action == "index":
        print(json.dumps({k: v[0] for k, v in load()[1].items()}, indent=2))
    else:
        raise ValueError("prepare, audit, compare or index")


if __name__ == "__main__":
    main()
