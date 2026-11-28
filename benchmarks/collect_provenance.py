#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""provenance の無い benchmarks/results/ours/*.json について、実測ログ側に
残っている識別情報を抽出し benchmarks/results/provenance_legacy.tsv を書く.

tsv 形式（ヘッダなし・tab 区切り 4 列）:
  <id>\t<git rev or unknown>\t<model sha or unknown>\t<source log path or unknown>

捏造禁止の原則:
  1. 対応付けは「レーン内の <id>.json と benchmarks/results/ours/<id>.json の
     バイト一致」でのみ行う。一致が無い id は来歴を断定しない（unknown）。
  2. git rev・model sha はレーン自身の記録からだけ引く。
     - outputs/rust/ours-bmc-2119832 … results.json の meta.repo_head（実在値）
       と、レーンに保存された <id>.smv の sha256。
     - outputs/rust/ours-head … レーンは JSON 以外（.smv 等）を保存しておらず、
       rev 自体は morning-report.md §2 に「HEAD c0f5aff・バイナリ sha256
       d3865a4f…（cargo build --locked --offline、2026-11-27 03:27 ビルド）」と
       記録がある。rev はそこから引くが、モデル SMV は保存されていないため
       model sha は unknown。
     - それ以外のレーン（mut-bmc-head / unity-bmc / oss-bmc 等）は BMC probe
       用で ours/*.json とは別経路。バイト一致が成立した場合だけ使い、
       記録が無ければ unknown。
  3. 結果 JSON 自体（status/exit_code/seconds/properties/witnesses）には
     識別情報が一切入っていない（2026-11-28 時点確認）。よってレーン対応が
     付かない id は git rev・model sha とも unknown。

使い方: python3 benchmarks/collect_provenance.py
（既存 provenance_legacy.tsv は上書き。stdout に抽出内訳と unknown 比率を出す）
標準ライブラリのみ。Python 3.9 互換。
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OURS_DIR = os.path.join(ROOT, "benchmarks", "results", "ours")
OUTPUTS_RUST = os.path.join(ROOT, "outputs", "rust")
OUT_TSV = os.path.join(ROOT, "benchmarks", "results", "provenance_legacy.tsv")

# レーン毎の git rev 記録（実在する記録そのもの。無いレーンは None）
LANE_REV_DOC = {
    # morning-report.md §2（2026-11-27 03:27 ビルド）:
    #   検証器 = /mnt/1ssd/ito/tbv/target/debug/workflow-smv
    #   sha256 d3865a4fa5ab49ec40e7593f5f01bb257e7c471e9dc5b7e34d266bc91e87795b
    #   HEAD c0f5aff
    "ours-head": {
        "git_rev": "c0f5aff",
        "binary_sha256": "d3865a4fa5ab49ec40e7593f5f01bb257e7c471e9dc5b7e34d266bc91e87795b",
        "citation": "morning-report.md §2",
    },
}
UNKNOWN = "unknown"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def lane_rev(lane_dir):
    """レーン自身の記録から git rev を引く。記録が無ければ unknown."""
    lane = os.path.basename(lane_dir)
    if lane in LANE_REV_DOC:
        return LANE_REV_DOC[lane]["git_rev"]
    # results.json の meta.repo_head に記録があるレーン（ours-bmc-2119832 形式）
    meta_path = os.path.join(lane_dir, "results.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f).get("meta", {})
            rev = str(meta.get("repo_head", "")).strip()
            if rev:
                return rev.split()[0]
        except (json.JSONDecodeError, OSError):
            pass
    return UNKNOWN


def find_provenance(case_id):
    """ours JSON とバイト一致する <lane>/<id>.json を探す.

    戻り値: (git_rev, model_sha, source) または (unknown, unknown, unknown)
    """
    ours_path = os.path.join(OURS_DIR, case_id + ".json")
    with open(ours_path, "rb") as f:
        ours_bytes = f.read()
    if not os.path.isdir(OUTPUTS_RUST):
        return UNKNOWN, UNKNOWN, UNKNOWN
    for lane in sorted(os.listdir(OUTPUTS_RUST)):
        lane_dir = os.path.join(OUTPUTS_RUST, lane)
        if not os.path.isdir(lane_dir):
            continue
        lane_json = os.path.join(lane_dir, case_id + ".json")
        if not os.path.isfile(lane_json):
            continue
        with open(lane_json, "rb") as f:
            if f.read() != ours_bytes:
                continue
        # バイト一致 = このレーンの生成物をそのまま保存した JSON
        rev = lane_rev(lane_dir)
        smv = os.path.join(lane_dir, case_id + ".smv")
        model_sha = sha256_file(smv) if os.path.isfile(smv) else UNKNOWN
        rel = os.path.relpath(lane_json, ROOT)
        return rev, model_sha, rel + " (byte-match)"
    return UNKNOWN, UNKNOWN, UNKNOWN


def main():
    ids = sorted(
        f[:-5] for f in os.listdir(OURS_DIR) if f.endswith(".json"))
    rows = []
    for case_id in ids:
        rev, msha, src = find_provenance(case_id)
        rows.append((case_id, rev, msha, src))
    with open(OUT_TSV, "w", encoding="utf-8") as f:
        for row in rows:
            f.write("\t".join(row) + "\n")
    n = len(rows)
    unk_rev = sum(1 for r in rows if r[1] == UNKNOWN)
    unk_sha = sum(1 for r in rows if r[2] == UNKNOWN)
    unk_src = sum(1 for r in rows if r[3] == UNKNOWN)
    print("wrote %s" % os.path.relpath(OUT_TSV, ROOT))
    print("rows=%d  git_rev unknown=%d (%.0f%%)  model_sha unknown=%d (%.0f%%)  source unknown=%d (%.0f%%)"
          % (n, unk_rev, 100.0 * unk_rev / n, unk_sha, 100.0 * unk_sha / n,
             unk_src, 100.0 * unk_src / n))
    for r in rows:
        if r[1] != UNKNOWN or r[3] != UNKNOWN:
            print("  identified: %s -> rev=%s model_sha=%s src=%s" % r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
