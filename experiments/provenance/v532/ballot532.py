"""Produce answer-free worksheets from frozen source metadata, never model results."""

import csv
import hashlib
import io
import sys
from pathlib import Path

from audit532 import REG, check, read, reports, save

COLUMNS = [
    "事例",
    "版",
    "媒体",
    "主定義ファイル数",
    "送受信組",
    "PR起点",
    "公式保存取得の直接記述",
    "資料上の不足",
    "追加で確認する根拠",
    "評価者",
    "既知情報",
    "条件固定の根拠",
    "外部forkの根拠",
    "送信側権限の根拠",
    "受信側権限の根拠",
    "同一世代の保存復元または遮断根拠",
    "方式Aの判定",
    "根拠の資料と行番号",
]


def make(out):
    _, units = reports(out.parent)
    records = read(REG / "cases.json")["cases"]
    records.sort(key=lambda item: hashlib.sha256(item["id"].encode()).digest())
    forms = io.StringIO()
    w = csv.writer(forms, lineterminator="\n")
    w.writerow(COLUMNS)
    index = {}
    for i, item in enumerate(records, 1):
        code = f"C{i:02}"
        index[code] = item["id"]
        for version, title in [("before", "前"), ("after", "後")]:
            unit = units.get(item["id"] + "-" + version)
            n = len(item.get("files", []))
            pr = direct = "未確認"
            paired = "未確定"
            if item["status"] == "reference":
                m = read(REG / item["existing_manifest"])
                phase = "pre-incident" if version == "before" else "mitigation"
                n = sum(
                    f["variant"] == phase
                    and f["upstreamPath"].endswith((".yml", ".yaml"))
                    for f in m["files"]
                )
                paired = "別枠"
                gap = "Cacheの既存事例"
                note = "当時の共有範囲と起動条件を別評価"
            elif not n:
                gap = "報告のみ"
                note = "両版の固定コミットと送受信定義"
            elif not unit:
                gap = "片側のみ"
                note = "同一版の相手側定義と起動元の対応"
            else:
                flags = unit[5]
                paired = "対応"
                pr = "含む" if flags["pull_request"] else "含まず"
                direct = "両側あり" if flags["artifact"] else "両側は揃わず"
                if not flags["pull_request"]:
                    gap = "別イベント"
                    note = "PR起点と同視せず当該イベントの権限を別確認"
                elif not flags["artifact"]:
                    gap = "直接記述不足"
                    note = "間接処理を含む固定版の取得規則"
                else:
                    gap = "実行条件と権限が未確定"
                    note = "対象世代の指定と保存先・復元先の対応"
            w.writerow(
                [code, title, item["channel"], n, paired, pr, direct, gap, note]
                + [""] * (len(COLUMNS) - 9)
            )
    save(out / "private-case-keys.json", index)
    for name in ("reviewer-A.csv", "reviewer-B.csv"):
        with (out / name).open("x", encoding="utf-8", newline="") as f:
            f.write(forms.getvalue())
    check(len(index) == 9, "case keys")


if __name__ == "__main__":
    make(Path(sys.argv[1]).resolve())
