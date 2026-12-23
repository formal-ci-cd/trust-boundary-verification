"""Two-stage review. No input execution and no machine judgements in the packet."""

import csv
import io
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
sys.path.insert(0, str(P.parent / "v221"))
import review

PAL = ["許可", "禁止", "記載なし"]
HEAD = ["識別子", "受入れ規則", "規則上の判定", "根拠とした文言", "不明な点"]
POLICY = [
    "この受信jobでは，外部PRの実行で保存された指定世代の報告を取得してよい．",
    "この受信jobに，外部PRの実行で保存された指定世代の報告を取得してはならない．",
    "報告は所定の期間保管する．外部PR由来の報告をこのjobで受け取ってよいかは，この文書では定めない．",
]


def csv_bytes(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def keys():
    return sorted(
        review.load()[1], key=lambda k: sha256(("policy-277/" + k).encode()).digest()
    )


def packet():
    original = review.render()
    text = original["問題.md"].decode()
    lines = text.splitlines()
    sections = [lines.index("## " + k) for k in sorted(keys())] + [len(lines)]
    blocks = {
        k: lines[start:end]
        for k, start, end in zip(
            sorted(keys()), sections[:-1], sections[1:], strict=True
        )
    }
    rule = {k: POLICY[i % len(POLICY)] for i, k in enumerate(keys())}
    results = {}
    for person in ("A", "B"):
        order = sorted(keys(), key=lambda k: sha256((person + k).encode()).digest())
        first = lines[: sections[0]]
        for k in order:
            first.extend(blocks[k])
        second = [
            "# この受渡しを禁止しているか",
            "",
            "第1部の回答を保存してから，こちらを読んでください．各項目は別々の仮想の運用です．各IDの対象は第1部の同じIDに記載された保存元・世代・受信先です．他の項目の規則を流用しないでください．",
            "",
            "1. 文書に基づき，受入れ規則に「許可」「禁止」「記載なし」のいずれかを記入してください．読取りや実行そのものは対象外です．",
            "2. 第1部の復元が可で，規則が禁止なら「違反」です．復元が不可であれば「不達」，復元が可で規則が許可なら「許可された復元」とします．復元が保留，または復元が可で規則が記載なしなら「保留」としてください．",
            "3. 根拠とした文言を記入してください．規則に記載がない場合や判断を保留する場合は，不明な点を併記してください．",
            "",
        ]
        for k in order:
            second.extend(["## " + k, "", rule[k], ""])
        base = person + "/"
        results[base + "第1部/問題.md"] = ("\n".join(first) + "\n").encode()
        results[base + "第1部/回答票.csv"] = csv_bytes(
            [review.HEAD] + [[k] + [""] * 6 for k in order]
        )
        results[base + "第2部/規則.md"] = ("\n".join(second) + "\n").encode()
        results[base + "第2部/回答票.csv"] = csv_bytes(
            [HEAD] + [[k] + [""] * 4 for k in order]
        )
    return results


def judge(receipt, policy):
    if receipt == "不可":
        return "不達"
    if receipt == "保留" or policy == "記載なし":
        return "保留"
    return "違反" if policy == "禁止" else "許可された復元"


def parse_rules(text, first=None):
    head, *rows = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    review.require(head == HEAD and len(rows) == 20, "規則表の項目")
    index = {}
    for row in rows:
        review.require(len(row) == 5, "列数")
        k, rule, verdict, basis, why = row
        review.require(k not in index and k in keys(), "重複または別の標本")
        if first is None:
            review.require(not any(row[1:]), "空欄ではない")
        else:
            review.require(
                rule in PAL and verdict == judge(first[k][2], rule) and basis.strip(),
                k + " 根拠か回答の矛盾",
            )
            if verdict == "保留" or rule == "記載なし":
                review.require(why.strip(), k + " 理由なし")
        index[k] = [rule, verdict]
    return index


def compare(a, b):
    result = {}
    for i, label in enumerate(review.HEAD[1:5] + HEAD[1:3]):
        c = Counter()
        for k in a:
            x, y = a[k][i], b[k][i]
            if "保留" in (x, y):
                c["保留"] += 1
            elif x == y:
                c["一致"] += 1
            else:
                c["相違"] += 1
        result[label] = dict(c)
    return result


def load_responses(first, second):
    a = review.parse(first.read_text())
    b = parse_rules(second.read_text(), a)
    return {k: a[k] + b[k] for k in a}


def main():
    action = sys.argv[1]
    if action == "compare":
        paths = list(map(Path, sys.argv[2:]))
        review.require(
            len(paths) == 4
            and all(
                not p.samefile(q) for i, p in enumerate(paths) for q in paths[i + 1 :]
            ),
            "4つの回答原本",
        )
        print(compare(load_responses(*paths[:2]), load_responses(*paths[2:])))
        return
    review.require(
        action in ("prepare", "audit") and len(sys.argv) == 3,
        "prepare, audit or compare",
    )
    root = Path(sys.argv[2])
    if action == "prepare":
        root.mkdir()
    for name, raw in packet().items():
        p = root / name
        if action == "prepare":
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("xb") as f:
                f.write(raw)
        review.require(p.read_bytes() == raw, name)
        if name.endswith(".csv"):
            if "第1部" in name:
                review.parse(raw.decode(), True)
            else:
                parse_rules(raw.decode())
    print("2 copies; 20 cases each; two blank answer sheets per copy")


if __name__ == "__main__":
    main()
