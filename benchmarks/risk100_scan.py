#!/usr/bin/env python3
"""Zenodo母集団から「侵害できてしまう構成」のリポジトリを100件集める走査。

手順: ハッシュ順に partial clone で .github/workflows だけ取得 → 静的スクリーニング
(PR由来の保存 + 権限付き取得・利用の形状) → workflow-smv でモデル生成 →
NuSMV zigzag k=12 (未決の危険旗のみ k=40 で再検証) → 危険旗到達を陽性とする。
結果は outputs/risk100-2026-12-02/ に results.jsonl / positives.jsonl / summary.json。
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "target/debug/workflow-smv"
NUSMV = Path("/Applications/NuSMV-2.7.0-macos-universal/bin/NUSMV".replace("NUSMV", "NuSMV"))
PROPS = [
    "transfer", "untrusted_saved", "untrusted_transfer",
    "privileged_untrusted_download", "untrusted_use",
    "privileged_untrusted_use", "possible_privileged_untrusted_use",
]
DANGER = [
    "untrusted_transfer", "privileged_untrusted_download",
    "untrusted_use", "privileged_untrusted_use",
    "possible_privileged_untrusted_use",
]
TRIGGER_PR = re.compile(r"^\s*-\s*pull_request\b|^\s*pull_request:", re.MULTILINE)
TRIGGER_RUN = re.compile(r"workflow_run")
SAVE_OPS = re.compile(r"(upload-artifact|actions/cache|/cache-save|\bactions/cache/restore\b|cache/save)")
FETCH_OPS = re.compile(r"(download-artifact|/cache-restore|cache/restore|cache/restore-keys|cache/restore-partial|download-workflow-artifact)")
SETUP_CACHE = re.compile(r"(setup-node|setup-java|setup-python|setup-dotnet|setup-go|setup-ruby|gradle/action|setup-php|flutter-action|caching)")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(argv: list[str], log: Path, seconds: int) -> int:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=seconds)
        log.write_text(proc.stdout + "\n" + proc.stderr)
        return proc.returncode
    except subprocess.TimeoutExpired:
        log.write_text("-- TIMEOUT --\n")
        return 124


def parse_invars(log: Path) -> dict[str, str]:
    """NuSMV の `-- invariant <text> is true/false` 行から旗別判定を取り出す。"""
    out: dict[str, str] = {}
    for line in log.read_text(errors="replace").splitlines():
        m = re.match(r"^--\s+invariant\s+(.*?)\s+is\s+(true|false)\s*$", line.strip())
        if not m:
            continue
        text, verdict = m.group(1), m.group(2)
        for prop in PROPS:
            if text.strip() == f"!{prop}":
                out[prop] = "unreachable" if verdict == "true" else "reachable"
    return out


def clone_workflows(repo: str, dest: Path, tmp: Path) -> list[str]:
    existing = list(dest.glob("*.y*ml")) if dest.is_dir() else []
    if existing:
        return [p.name for p in existing]
    if dest.is_dir():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    if tmp.exists():
        shutil.rmtree(tmp)
    url = f"https://github.com/{repo}.git"
    for attempt in range(2):
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", url, str(tmp)],
            capture_output=True, text=True, timeout=120)
        if proc.returncode == 0:
            subprocess.run(["git", "-C", str(tmp), "sparse-checkout", "set", ".github/workflows"],
                           capture_output=True, text=True, timeout=120)
            workdir = tmp / ".github" / "workflows"
            names = []
            if workdir.is_dir():
                for f in sorted(workdir.rglob("*")):
                    if f.is_file() and f.suffix in (".yml", ".yaml"):
                        shutil.copy(f, dest / f.name)
                        names.append(f.name)
            shutil.rmtree(tmp, ignore_errors=True)
            return names
        time.sleep(30 * (attempt + 1))
    shutil.rmtree(tmp, ignore_errors=True)
    raise RuntimeError("clone failed")


def shape_hit(files: dict[str, str]) -> tuple[list[str], list[str], list[str], bool]:
    producers = [n for n, t in files.items() if TRIGGER_PR.search(t) and (SAVE_OPS.search(t) or SETUP_CACHE.search(t))]
    consumers = [n for n, t in files.items() if TRIGGER_RUN.search(t) and FETCH_OPS.search(t)]
    same_run = [n for n, t in files.items() if TRIGGER_PR.search(t) and SAVE_OPS.search(t) and FETCH_OPS.search(t)]
    return producers, consumers, same_run, bool(producers and (consumers or same_run))


def scan_repo(name: str, out_root: Path, depth_fast: int, depth_slow: int,
              sec_fast: int, sec_slow: int) -> dict:
    case = out_root / "cases" / name.replace("/", "+")
    yaml_dir, tmp = case / "source", case / "_tmpclone"
    record: dict = {"repo": name, "scenarios": [], "outcome": "shape-checked"}
    try:
        names = clone_workflows(name, yaml_dir, tmp)
    except Exception as exc:  # noqa: BLE001
        record["outcome"] = f"clone-failed"
        return record
    shutil.rmtree(case / "_tmpclone", ignore_errors=True)
    files = {p.name: p.read_text(errors="replace") for p in yaml_dir.glob("*.y*ml")}
    if not files:
        record["outcome"] = "no-workflows"
        return record
    producers, consumers, same_run, hit = shape_hit(files)
    record["workflows"] = len(files)
    if not hit:
        record["outcome"] = "no-shape"
        shutil.rmtree(yaml_dir, ignore_errors=True)
        return record
    # 入力は最大10ファイル（producer/consumer優先の決定的順。workflow_run上流の取りこぼしを防ぐ）
    ordered = list(dict.fromkeys(producers + consumers + sorted(files)))[:10]
    minimal = list(dict.fromkeys(producers[:2] + consumers[:2]))
    pairs = [[pr, co] for pr in producers[:2] for co in consumers[:2]][:4]
    scenario_defs = []
    if producers and consumers:
        for label, dw, extra in (("chain-default-read", False, []),
                                 ("chain-default-write", True, []),
                                 ("chain-historical-2025", True, ["--cache-policy", "github-historical-2025"])):
            scenario_defs.append((label, [ordered, minimal] + pairs, dw, extra))
    for f in same_run[:1]:
        scenario_defs.append(("same-run", [[f]], False, []))
        scenario_defs.append(("same-run-write", [[f]], True, []))
    for label, orders, default_write, extra in scenario_defs:
        sdir = case / label
        sdir.mkdir(exist_ok=True)
        model = sdir / "model.smv"
        log = sdir / "compile.log"
        used = None
        for order in orders:
            model.unlink(missing_ok=True)
            inputs = [str(yaml_dir / f) for f in order]
            compile_argv = [str(COMPILER), "compile", *inputs, "--output", str(model),
                            "--run", "run0", "--event", "pull_request", "--fork", "true",
                            "--repository-default-write", "true" if default_write else "false", *extra]
            code = command(compile_argv, log, 60)
            if code != 0:
                model.unlink(missing_ok=True)
                compile_argv.append("--no-job-limit")
                code = command(compile_argv, log, 60)
            if code == 0 and model.is_file():
                used = order
                break
        if used is None:
            record["scenarios"].append({"label": label, "outcome": "compile-failed"})
            continue
        source = model.read_text()
        body = "\n".join(l for l in source.splitlines() if not l.startswith("CTLSPEC"))
        probe = sdir / "probe.smv"
        probe.write_text(body + "\nINVARSPEC FALSE;\n" + "".join(f"INVARSPEC !{p};\n" for p in PROPS))
        script = sdir / "probe.commands"
        script.write_text(f'read_model -i "{probe}"\ngo_bmc\ncheck_invar_bmc_inc -a zigzag -k {depth_fast}\nquit\n')
        log2 = sdir / "probe.log"
        command([str(NUSMV), "-source", script], log2, sec_fast)
        verdicts = parse_invars(log2)
        nonempty = "-- invariant FALSE\nis false" in log2.read_text(errors="replace").replace("\r", "") or \
            re.search(r"invariant FALSE\s*\n?\s*is false", log2.read_text(errors="replace"))
        # 未決の危険旗のみ k=slow で再検証（1回）
        undecided = [p for p in DANGER if verdicts.get(p) == "undecided" or p not in verdicts]
        if undecided and len(undecided) <= 7:
            script2 = sdir / "probe2.commands"
            script2.write_text(f'read_model -i "{probe}"\ngo_bmc\ncheck_invar_bmc_inc -a zigzag -k {depth_slow}\nquit\n')
            log3 = sdir / "probe2.log"
            command([str(NUSMV), "-source", script2], log3, sec_slow)
            v2 = parse_invars(log3)
            for p in undecided:
                if p in v2:
                    verdicts[p] = v2[p]
        reached = {p: verdicts.get(p) for p in PROPS if verdicts.get(p) == "reachable"}
        record["scenarios"].append({
            "label": label, "outcome": "checked", "inputs": used,
            "files": order, "default_write": default_write,
            "verdicts": verdicts, "reached_danger": sorted(set(reached) & set(DANGER)),
            "model_sha256": sha256(model), "probe_sha256": sha256(probe),
        })
    shutil.rmtree(yaml_dir.parent / "_tmpclone", ignore_errors=True)
    return record


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--universe", type=Path, default=ROOT / "outputs/oss-sample-2026-12-01/repositories.csv.gz")
    ap.add_argument("--out", type=Path, default=ROOT / "outputs/risk100-2026-12-02")
    ap.add_argument("--target", type=int, default=100)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--depth-fast", type=int, default=12)
    ap.add_argument("--depth-slow", type=int, default=40)
    ap.add_argument("--sec-fast", type=int, default=8)
    ap.add_argument("--sec-slow", type=int, default=24)
    ap.add_argument("--wall-seconds", type=int, default=7 * 3600)
    ap.add_argument("--skip-existing", action="store_true", default=True)
    args = ap.parse_args()

    out_root = args.out
    (out_root / "cases").mkdir(parents=True, exist_ok=True)
    results_path = out_root / "results.jsonl"
    positives_path = out_root / "positives.jsonl"
    done = set()
    positives = 0
    if results_path.is_file():
        for line in results_path.read_text().splitlines():
            rec = json.loads(line)
            done.add(rec["repo"])
            if any(s.get("reached_danger") for s in rec.get("scenarios", [])):
                positives += 1
    with gzip.open(args.universe, "rt") as fh:
        rows = [r["name"] for r in csv.DictReader(fh) if "/" in r.get("name", "")]
    rows.sort(key=lambda n: hashlib.sha256(n.encode()).hexdigest())

    lock = threading.Lock()
    counters: Counter = Counter()
    start = time.time()
    stop = threading.Event()
    rf = results_path.open("a")
    pf = positives_path.open("a")

    def worker(repo: str) -> None:
        nonlocal positives
        if stop.is_set():
            return
        try:
            rec = scan_repo(repo, out_root, args.depth_fast, args.depth_slow,
                            args.sec_fast, args.sec_slow)
        except Exception as exc:  # noqa: BLE001
            rec = {"repo": repo, "scenarios": [], "outcome": f"error:{type(exc).__name__}"}
        with lock:
            rf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rf.flush()
            counters[rec["outcome"]] += 1
            if any(s.get("reached_danger") for s in rec.get("scenarios", [])):
                positives += 1
                pf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                pf.flush()
                print(f"POSITIVE #{positives} {repo} "
                      f"{[s['label'] for s in rec['scenarios'] if s.get('reached_danger')]}", flush=True)
            if positives % 10 == 0 and rec["outcome"] not in ("no-shape",):
                print(f"[{counters}] positives={positives} elapsed={time.time()-start:.0f}s", flush=True)
            if positives >= args.target:
                stop.set()
            if time.time() - start > args.wall_seconds:
                stop.set()

    remaining = [n for n in rows if n not in done]
    print(f"universe={len(rows)} remaining={len(remaining)} positives already={positives}", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for repo in remaining:
            if stop.is_set():
                break
            pool.submit(worker, repo)
        pool.shutdown(wait=True)
    rf.close()
    pf.close()
    summary = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "universe_total": len(rows), "processed_since_start": sum(counters.values()),
        "positives_total": positives, "outcomes": dict(counters),
        "compiler_sha256": sha256(COMPILER), "nusmv": str(NUSMV),
        "depth_fast": args.depth_fast, "depth_slow": args.depth_slow,
        "policy": "github-current-2026-11-14 (compile default)",
        "scenario_note": "chain-default-read/write と same-run。event=pull_request, fork=true 固定。",
    }
    (out_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    sys.exit(main())
