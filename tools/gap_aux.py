#!/usr/bin/env python3
"""corpus-gap aux 段階プローブ: map.json から状態変数名を解決し、単条 INVARSPEC を
NuSMV zigzag k≤20 にかける。登録期待値は benchmarks/results/corpus_gap_labels.tsv。
判定語彙は本体レーンと同じ（is true=境界内不達 / is false=到達）。"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

out = Path(sys.argv[1])
nusmv = sys.argv[2]
# GAP_AUX_IDS="id1 id2" で対象を絞れる（既定は全件=従来動作。既存 aux ログの
# mtime 証拠を守るため追測定では新 id だけ実行する）。
AUX_IDS = set(os.environ.get("GAP_AUX_IDS", "").split())


def hexatom(text: str) -> str:
    return "v" + text.encode().hex()


def load(id_):
    return json.loads((out / f"{id_}.smv.map.json").read_text())


def job_index(m, run, jobid):
    for i, j in enumerate(m["ir"]["jobs"]):
        if j["run"] == run and j["id"] == jobid:
            return i
    raise KeyError(f"job {run}/{jobid}")


def filevar(m, run, jobid, rel):
    j = job_index(m, run, jobid)
    name = f"file_j{j}_{hexatom('/workspace/' + rel)}"
    assert name in m["variables"], f"missing file var {name}"
    return name


def slotvar(m, key):
    pat = re.compile(rf"^output_j\d+_s\d+_{hexatom(key)}$")
    hits = [k for k in m["variables"] if pat.match(k)]
    assert len(hits) == 1, f"slot {key}: {hits}"
    return hits[0]


def obj(m, name):
    hits = [o["id"] for o in m["objects"] if o["name"] == name]
    assert len(hits) == 1, f"object {name}: {hits}"
    return hits[0]


def pc(m, run, jobid):
    # pc の状態値は smv では素の識別子（waiting/s0/done/failed/skipped/cancelled）。
    # hex アトム（v736b6970706564 など）は別 domain の定数であり比較は成立しない
    # （初回 encoding で無意味な is true / 型エラーが出たため 2026-11-29 修正）。
    return f"pc_j{job_index(m, run, jobid)}"


def objs(m, name):
    hits = [o["id"] for o in m["objects"] if o["name"] == name]
    assert hits, f"object {name}: none"
    return hits


SPECS = {
    "GAP-TAMPER": [
        ("tamper-content",
         lambda m: f"!({filevar(m, 1, 'consume', 'tdir/payload.txt')}_content = {hexatom('tampered-after-verify\n')})"),
        ("flag-persists",
         lambda m: f"!({filevar(m, 1, 'consume', 'tdir/payload.txt')}_content = {hexatom('tampered-after-verify\n')} & !{filevar(m, 1, 'consume', 'tdir/payload.txt')}_untrusted)"),
    ],
    "GAP-TAMPER-DERIVED": [
        # template 連結値（'tampered-' + file 由来）は閉じた scalar 集合に無いため
        # compile が scalar-concatenation 診断で content を __unrepresented_content__ に
        # map する（diagnostics 実在）。プローブは该当 atom との比較に修正（2026-11-29）。
        ("tamper-content",
         lambda m: (lambda fv: f"!({fv} & {fv}_content = {hexatom('__unrepresented_content__')})")(filevar(m, 1, 'consume', 'tdir/payload.txt'))),
        ("flag-persists",
         lambda m: (lambda fv: f"!({fv} & {fv}_content = {hexatom('__unrepresented_content__')} & !{fv}_untrusted)")(filevar(m, 1, 'consume', 'tdir/payload.txt'))),
    ],
    "GAP-DIGEST-SOURCE-a": [
        ("mismatch-reachable",
         lambda m: f"!({slotvar(m, 'verified')} = {hexatom('false')})"),
    ],
    "GAP-DIGEST-SOURCE-b": [
        ("selfref-mismatch",
         lambda m: f"!({slotvar(m, 'verified')} = {hexatom('false')})"),
        ("expected-slot-tainted",
         lambda m: f"!({slotvar(m, 'digest')}_untrusted)"),
    ],
    "GAP-REPLACE-replace": [
        ("upload-object-exists", lambda m: f"!({obj(m, 'GAPR-PAYLOAD')})"),
    ],
    "GAP-REPLACE-derive": [
        ("upload-object-exists", lambda m: f"!({obj(m, 'GAPR-PAYLOAD')})"),
    ],
    "GAP-CACHE2ART-pr": [
        ("cache-object-saved", lambda m: f"!({obj(m, 'CG2A')})"),
        ("relay-object-never", lambda m: f"!({obj(m, 'GAP-C2A-RELAY')})"),
    ],
    "GAP-CACHE2ART-open": [
        ("cache-object-saved", lambda m: f"!({obj(m, 'CG2A')})"),
        ("relay-object-saved", lambda m: f"!({obj(m, 'GAP-C2A-RELAY')})"),
    ],
    "GAP-COND-SAVE-FIRE": [
        ("save-fires", lambda m: f"!({obj(m, 'COND-S')})"),
    ],
    "GAP-COND-SAVE-NEG": [
        ("save-never", lambda m: f"!({obj(m, 'COND-S')})"),
    ],
    "GAP-BASESCOPE-develop": [
        ("base-member-restored",
         lambda m: f"!({filevar(m, 0, 'consume', 'cdir/from-develop.txt')})"),
        ("default-member-never",
         lambda m: f"!({filevar(m, 0, 'consume', 'cdir/from-main.txt')})"),
        # 両 object 保存済みなら restore は base（develop）候補を選ぶ（順位決定性）。
        ("both-present-base-wins",
         lambda m: f"!({' & '.join(objs(m, 'BS-K'))} & {filevar(m, 0, 'consume', 'cdir/from-main.txt')})"),
    ],
    "GAP-BASESCOPE-main": [
        ("base-member-never",
         lambda m: f"!({filevar(m, 0, 'consume', 'cdir/from-develop.txt')})"),
        ("default-member-restored",
         lambda m: f"!({filevar(m, 0, 'consume', 'cdir/from-main.txt')})"),
    ],
    "GAP-NEEDSFAIL-fail": [
        ("upload-object-exists", lambda m: f"!({obj(m, 'NF-PAYLOAD')})"),
        ("consume-skipped",
         lambda m: f"!({pc(m, 1, 'consume')} = skipped)"),
        ("consume-never-done",
         lambda m: f"!({pc(m, 1, 'consume')} = done)"),
    ],
    "GAP-NEEDSFAIL-ok": [
        ("consume-done",
         lambda m: f"!({pc(m, 1, 'consume')} = done)"),
        ("consume-never-skipped",
         lambda m: f"!({pc(m, 1, 'consume')} = skipped)"),
    ],
    "GAP-SELFDEF-ON": [
        ("cache-object-saved", lambda m: f"!({obj(m, 'SELFDEF-C')})"),
        ("mismatch-reachable",
         lambda m: f"!({slotvar(m, 'ok')} = {hexatom('false')})"),
        # if 守護の直接証明: digest 不一致（ok='false'）状態で restore の file が立たない。
        ("guard-blocks-restore",
         lambda m: f"!({filevar(m, 2, 'consume', 'cdir/data.txt')} & {slotvar(m, 'ok')} = {hexatom('false')})"),
        # 守護が単独 false ではない: ok='true' path で restore は発火する。
        ("restore-under-ok",
         lambda m: f"!({filevar(m, 2, 'consume', 'cdir/data.txt')} & {slotvar(m, 'ok')} = {hexatom('true')})"),
    ],
    "GAP-SELFDEF-OFF": [
        ("cache-object-saved", lambda m: f"!({obj(m, 'SELFDEF-C')})"),
        ("mismatch-reachable",
         lambda m: f"!({slotvar(m, 'ok')} = {hexatom('false')})"),
        # ON 側 guard-blocks-restore と反転（if 不在なら ok=false でも復元 file が立つ）。
        ("guardless-restore-on-mismatch",
         lambda m: f"!({filevar(m, 2, 'consume', 'cdir/data.txt')} & {slotvar(m, 'ok')} = {hexatom('false')})"),
    ],
}


def run_aux(id_, label, expr):
    probe = (out / f"{id_}.probe.smv").read_text().splitlines()
    lines = [l for l in probe if not l.startswith(("CTLSPEC ", "INVARSPEC"))]
    dst = out / f"{id_}.{label}.smv"
    dst.write_text("\n".join(lines) + f"\nINVARSPEC {expr};\n")
    script = out / f"{id_}.{label}.nusmv.txt"
    script.write_text(
        f"read_model -i {dst}\ngo_bmc\nbmc_pick_state -r\n"
        f"check_invar_bmc_inc -a zigzag -k 20\nquit\n")
    log = out / f"{id_}.{label}.log"
    try:
        p = subprocess.run([nusmv, "-source", str(script)],
                           timeout=300, capture_output=True, text=True)
        rc = p.returncode
        log.write_text(p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        rc = 124
        log.write_text("TIMEOUT\n")
    log.write_text(log.read_text() + f"EXPR {expr}\nEXIT {rc}\n")
    print(f"AUX {id_} {label} rc={rc}")


for id_, specs in SPECS.items():
    if AUX_IDS and id_ not in AUX_IDS:
        continue
    if not (out / f"{id_}.smv.map.json").exists():
        for label, _ in specs:
            (out / f"{id_}.{label}.log").write_text("MISSING MODEL (compile 失敗)\n")
        continue
    m = load(id_)
    for label, build in specs:
        try:
            run_aux(id_, label, build(m))
        except Exception as e:  # 解決失敗は正直にログへ残す（捏造しない）
            (out / f"{id_}.{label}.log").write_text(f"RESOLVE-FAIL {e!r}\n")
            print(f"AUX {id_} {label} RESOLVE-FAIL {e!r}")
