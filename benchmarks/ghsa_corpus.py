#!/usr/bin/env python3
"""GHSA tier A の詳細を取り、workflow YAML 級の修正前後ペアを corpus-ghsa/ に作る.

分類:
  W クラス: 修正コミットが .github/workflows/*.yml に触れる（本研究の主コーパス）
  A クラス: action 実装コードの広告（workflow YAML 級ではない。記録のみ）
各 W クラスは pre/（修正コミットの親）と post/（修正コミット）の YAML を保存し、
advisory の summary をラベルとして labels.tsv に積む.
"""
import json
import re
import time
import urllib.request
from pathlib import Path

API = "https://api.github.com"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "research-corpus"}


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read()), r.status
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read()), e.code
        except Exception:
            return {"error": str(e)}, e.code


def commit_files(owner_repo, sha):
    data, status = get(f"{API}/repos/{owner_repo}/commits/{sha}")
    if status != 200:
        return None, status
    files = [f["filename"] for f in data.get("files", [])]
    return [f for f in files if f.startswith(".github/workflows")], status


def fetch_workflow(owner_repo, path, ref):
    data, status = get(f"{API}/repos/{owner_repo}/contents/{path}?ref={ref}")
    if status != 200 or "content" not in data:
        return None
    import base64
    return base64.b64decode(data["content"])


def main():
    cand = json.loads(Path("benchmarks/results/ghsa_candidates.json").read_text())
    root = Path("benchmarks/corpus-ghsa")
    root.mkdir(exist_ok=True)
    rows = []
    for rec in cand["tier_a"]:
        ghsa = rec["ghsa_id"]
        detail, status = get(f"{API}/advisories/{ghsa}")
        time.sleep(1.5)
        if status != 200:
            rows.append({"ghsa": ghsa, "class": "error", "note": f"detail HTTP {status}"})
            continue
        patches = [r for r in (detail.get("references") or []) if "/commit/" in r]
        vuln = None
        for v in detail.get("vulnerabilities", []):
            pkg = (v.get("package") or {}).get("name", "")
            if "/" in pkg:
                vuln = pkg
                break
        wf_files, used_commit = [], None
        for ref in patches[:3]:
            m = re.search(r"github\.com/([^/]+/[^/]+)/commit/([0-9a-f]{7,40})", ref)
            if not m:
                continue
            owner_repo, sha = m.group(1), m.group(2)
            files, st = commit_files(owner_repo, sha)
            time.sleep(1.5)
            if files:
                wf_files, used_commit = files, (owner_repo, sha)
                break
        label = (rec["summary"] or "").replace("\t", " ")
        if wf_files:
            owner_repo, sha = used_commit
            cls = "W"
            base = root / ghsa
            got = []
            for path in wf_files[:3]:
                for tag, ref in (("pre", f"{sha}^"), ("post", sha)):
                    content = fetch_workflow(owner_repo, path, ref)
                    if content:
                        out = base / tag / ".github" / "workflows" / Path(path).name
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(content)
                        got.append(f"{tag}/{Path(path).name}")
            rows.append({"ghsa": ghsa, "class": cls, "repo": owner_repo, "commit": sha,
                         "files": got, "label": label, "severity": rec["severity"]})
            print(f"W {ghsa} {rec['severity']} {owner_repo} → {got}")
        else:
            rows.append({"ghsa": ghsa, "class": "A", "package": vuln or ", ".join(rec["packages"] or []),
                         "label": label, "severity": rec["severity"],
                         "note": "workflow YAML修正なし（action実装級）"})
            print(f"A {ghsa} {rec['severity']} {vuln or rec['packages']}")

    with open("benchmarks/results/ghsa_corpus.tsv", "w") as f:
        cols = ["ghsa", "class", "severity", "repo", "commit", "files", "package", "label", "note"]
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")) for c in cols) + "\n")
    print(f"完了: W={sum(1 for r in rows if r['class']=='W')} A={sum(1 for r in rows if r['class']=='A')} → benchmarks/results/ghsa_corpus.tsv")


if __name__ == "__main__":
    main()
