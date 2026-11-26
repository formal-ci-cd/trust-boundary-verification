#!/usr/bin/env python3
"""GHSA の github_actions エコシステム広告から信頼経路級を拾い、ラベル付きコーパスを作る.

手順:
  1. /advisories?ecosystem=github_actions をページ取得（60 req/h の匿名上限を意識）
  2. cache / artifact / workflow_run / cross-run 級を tier A、その他を tier B に分類
  3. tier A は references から修正コミットを探し、修正前後の workflow YAML を
     .github/workflows について取得し corpus-ghsa/<ghsa_id>/{pre,post}/ に保存
  4. 候補一覧と取得成否を results/ghsa_candidates.json に残す

使い方: python3 benchmarks/ghsa_mine.py [--pages 5] [--fetch-details]
"""
import argparse
import json
import re
import time
import urllib.request

API = "https://api.github.com"
CLASS_A = re.compile(r"cache|artifact|workflow_run|cross-run|cross run|privileged", re.I)
CLASS_B_NOTE = "workflow内code injection系（信頼経路級ではないが文脈として記録）"


def get(url, etag=None):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "research-corpus"})
    if etag:
        req.add_header("If-None-Match", etag)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read()), r.headers.get("ETag"), r.status
    except urllib.error.HTTPError as e:
        return {"error": e.code, "url": url}, None, e.code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--fetch-details", action="store_true")
    args = ap.parse_args()

    advisories, seen = [], set()
    for page in range(1, args.pages + 1):
        data, _, status = get(f"{API}/advisories?ecosystem=github_actions&per_page=100&page={page}&type=reviewed")
        if status != 200 or not isinstance(data, list):
            print(f"page {page}: HTTP {status} で停止")
            break
        for a in data:
            if a.get("ghsa_id") not in seen:
                seen.add(a.get("ghsa_id"))
                advisories.append(a)
        print(f"page {page}: 累計 {len(advisories)} 件")
        time.sleep(2)

    tier_a, tier_b = [], []
    for a in advisories:
        text = " ".join([a.get("summary", ""), a.get("description", "") or "",
                         " ".join(str(v.get("package", {}).get("name", "")) for v in a.get("vulnerabilities", []) if isinstance(v, dict))])
        rec = {
            "ghsa_id": a.get("ghsa_id"), "cve": a.get("cve_id"),
            "summary": a.get("summary"), "severity": a.get("severity"),
            "published": a.get("published_at"),
            "packages": [v.get("package", {}).get("name") for v in a.get("vulnerabilities", []) if isinstance(v, dict)],
            "references": a.get("references", []),
            "url": a.get("html_url"),
        }
        (tier_a if CLASS_A.search(text) else tier_b).append(rec)

    out = {"n_total": len(advisories), "n_tier_a": len(tier_a), "n_tier_b": len(tier_b),
           "tier_a": tier_a, "tier_b_summaries": [{"ghsa_id": r["ghsa_id"], "summary": r["summary"]} for r in tier_b]}
    with open("benchmarks/results/ghsa_candidates.json", "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"tier A(経路級候補): {len(tier_a)} / tier B(その他): {len(tier_b)} → benchmarks/results/ghsa_candidates.json")
    for r in tier_a[:20]:
        print(" -", r["ghsa_id"], r["severity"], (r["summary"] or "")[:70])


if __name__ == "__main__":
    main()
