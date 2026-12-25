"""Compute observed joint and separate counts and empirical solver timings from both archives."""

import gzip
import hashlib
import json
import sys
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]


def need(cond, what):
    if not cond:
        raise ValueError(what)


def load(v, digest):
    d = V / f"v{v}"
    summary = json.loads((d / "expected.json").read_bytes())
    b = (d / "results.json.gz").read_bytes()
    need(hashlib.sha256(b).hexdigest() == digest, v)
    data = json.loads(gzip.decompress(b))
    need(data["pin"] == summary["digest"], "registration")
    return summary["labels"], data["rows"]


def render():
    labels, a = load(
        375, "d7d1e428e111e6eeeb6a8ee7d56e577e1e27b9e66a5f3ddafd85f5a3d344fb08"
    )
    names, b = load(
        380, "58b445cc5dc280003638dd21b40edcb89370e353442a3c1194ae1f406eab837f"
    )
    need(
        labels == names
        and len(set(labels)) == 48
        and a.keys() == b.keys()
        and len(a) == 53760,
        "keys",
    )
    f = [labels.index(f"j{i}_failed") for i in range(5)]
    r, j, branch = map(
        labels.index,
        (
            "no_pr_object_restored",
            "no_pr_artifact_boundary",
            "no_boundary_outcome_saved_entry_branch",
        ),
    )
    table = [
        "# 失敗と復元の同時成立を調べた結果",
        "",
        "各行は同じ8,960代表．別々は「送信失敗が可能」かつ「復元が可能」，同時は失敗時の書込み側で同じ生成物を復元する実行がある設定数．分岐はある保存直後の同一状態から境界を跨ぐ終了と跨がない終了の両方に進める設定数．時間とRSSは各NuSMVプロセスの値．",
        "",
        "|条件|成功を要求する範囲|別々|同時|別々だけ|分岐|時間中央値（ms）|最大RSS（MiB）|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    changes = []
    for mode in ("AAAAA", "AAAAD", "AAAAF", "DDDDA", "DDDDD", "DDDDF"):
        keys = [k for k in a if k.endswith("-" + mode)]
        need(len(keys) == 8960, "size")
        for cat, data in (("直接", a), ("祖先も含む", b)):
            bits = [data[k][0] for k in keys]
            separate = [v[r] == "1" and any(v[i] == "1" for i in f) for v in bits]
            need(
                all(x or v[j] == "0" for x, v in zip(separate, bits, strict=True)),
                "inclusion",
            )
            total = sum(separate)
            joint = sum(v[j] == "1" for v in bits)
            split = sum(v[branch] == "1" for v in bits)
            ms = median(data[k][5] for k in keys)
            rss = max(data[k][6] for k in keys) / 2**20
            table.append(
                f"|{mode}|{cat}|{total:,}|{joint:,}|{total - joint:,}|{split:,}|{ms:.1f}|{rss:.1f}|"
            )
        delta = [(a[k][0], b[k][0]) for k in keys]
        n = sum(x != y for x, y in delta)
        lost = sum(x[j] > y[j] for x, y in delta)
        gained = sum(x[j] < y[j] for x, y in delta)
        changes.append(f"|{mode}|{n:,}|{lost:,}|{gained:,}|")
    table += [
        "",
        "|条件|48問のいずれかに差|同時成立が消失|同時成立が新規に出現|",
        "|---|---:|---:|---:|",
        *changes,
    ]
    return "\n".join(table) + "\n"


if __name__ == "__main__":
    doc = render()
    if sys.argv[1:] == ["--print"]:
        print(doc, end="")
    else:
        need(doc == (V / "v380/measured.md").read_text(), "tables")
        print("2 x 53,760 rows, paired by setting")
