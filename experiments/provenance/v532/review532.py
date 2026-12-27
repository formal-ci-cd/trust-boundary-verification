"""Read-only paired ballot checks. No labels are inferred from a tool's output."""

import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
PIN = "ad171697c3168ae3342fce45d9f2a2939fb85b73d8b83009f2b9fdd8bbc9e49e"
FINAL = {"到達", "不達"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def template():
    raw = (D / "ballot.csv").read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN, "原票の指紋が違います")
    return list(csv.reader(io.StringIO(raw.decode("utf-8")), strict=True))


def tagged(cell):
    tag, _, proof = cell.partition("|")
    need(
        tag.strip()
        and proof.strip().casefold()
        not in {
            "",
            "-",
            "?",
            "n/a",
            "none",
            "unknown",
            "未記入",
            "未確認",
            "なし",
            "不明",
        },
        "根拠が不足しています",
    )
    return tag.strip(), proof.strip()


def assess(key, fields):
    who, prior, setting, fork, source, receiver, transfer, label, evidence = fields
    need(
        who and prior in ("あり", "なし") and label in FINAL | {"未確定", "対象外"},
        "記入者，既知情報，判定を確認してください",
    )
    identity, location = tagged(evidence)
    need(
        identity == "/".join(key) and re.fullmatch(r"\S.*:L[1-9][0-9]*", location),
        "証拠の事例，版，行番号を確認してください",
    )
    if label not in FINAL:
        return None
    condition, _ = tagged(setting)
    facts = tuple(tagged(v)[0] for v in (fork, source, receiver, transfer))
    need(
        facts[0] == "外部fork"
        and set(facts[1:3]) <= {"書込可", "書込不可"}
        and facts[3] in ("復元", "遮断"),
        "根拠の区分が不正です",
    )
    hit = facts[1:] == ("書込不可", "書込可", "復元")
    need(hit == (label == "到達"), "判定と権限・受渡しの記録が矛盾しています")
    return (condition, label, facts) if prior == "なし" else None


def load(rows, original):
    need(
        len(rows) == len(original) and rows[0] == original[0],
        "行数または見出しが違います",
    )
    reviewers = set()
    votes = {}
    for line, (row, t) in enumerate(zip(rows[1:], original[1:], strict=True), 2):
        need(
            len(row) == len(t) and row[:9] == t[:9],
            f"{line}行目のID，版，固定欄または列数が違います",
        )
        key = tuple(row[:2])
        need(key not in votes, "事例と版の重複")
        answer = [s.strip() for s in row[9:]]
        votes[key] = None
        if not any(answer):
            continue
        reviewers.add(unicodedata.normalize("NFKC", answer[0]).strip().casefold())
        try:
            votes[key] = assess(key, answer)
        except ValueError as exc:
            raise ValueError(f"{line}行目 {exc}") from exc
    need(len(reviewers) <= 1, "一枚に複数の記入者がいます")
    return votes, reviewers


def compare(original, left, right):
    a, first = load(left, original)
    b, second = load(right, original)
    need(not first & second, "同じ記入者の二票です")
    eligible = {
        (r[0], r[1])
        for r in original[1:]
        if r[2:7] == ["Artifact", "2", "対応", "含む", "両側あり"]
    }
    cases = {n for n, v in a}
    counts = Counter({"一致": 0, "相違": 0, "保留": 0})
    for n in cases:
        keys = [(n, side) for side in ("前", "後")]
        need(all(k in a for k in keys), "前後の版が揃っていません")
        if not eligible.issuperset(keys):
            continue
        votes = [r[k] for k in keys for r in (a, b)]
        if None in votes or len({v[0] for v in votes}) != 1:
            counts["保留"] += 1
        else:
            counts["一致" if all(a[k] == b[k] for k in keys) else "相違"] += 1
    candidate = sum(counts.values())
    return {
        "全事例": len(cases),
        "構文候補外": len(cases) - candidate,
        "構文候補": candidate,
        "候補の前後組": dict(counts),
        "採用可能": counts["一致"],
        "全事例の採用保留または相違": len(cases) - counts["一致"],
    }


def review(a, b):
    def read(path):
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f, strict=True))

    return compare(template(), read(a), read(b))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("review532.py reviewer-A.csv reviewer-B.csv")
    try:
        print(
            json.dumps(review(*map(Path, sys.argv[1:])), ensure_ascii=False, indent=2)
        )
    except (ValueError, OSError, csv.Error) as exc:
        raise SystemExit(f"集計不採用　{exc}") from None
