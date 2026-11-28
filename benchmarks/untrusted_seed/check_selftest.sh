#!/usr/bin/env bash
# check.py 回帰テスト（checker v2 の fail-safe 挙動）。
# 実行: bash benchmarks/untrusted_seed/check_selftest.sh
# 期待: 全ケース PASS 終了码 0。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECK="$HERE/check.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

run_check() { # $1 = smv path → stdout JSON (1 line)
  python3 "$CHECK" "$1"
}

# ---------------------------------------------------------------------------
# (a) 最小違反モデル: case なし直接更新 `next(u) := (x = 1);`（TRUE 源が非シード）
#     → violation が出てはならず、「不達」と言わず、「違反あり」結論になること。
# ---------------------------------------------------------------------------
cat > "$TMP/a_direct_violation.smv" <<'SMV'
MODULE main
VAR
  u_untrusted : boolean;
  x : 0..1;
ASSIGN
  init(u_untrusted) := FALSE;
  init(x) := 0;
  next(u_untrusted) := (x = 1);
  next(x) := x;
SMV
run_check "$TMP/a_direct_violation.smv" | python3 -c '
import json, sys
r = json.load(sys.stdin)
viols = r.get("unseeded_true_sources", [])
assert any(v["var"] == "u_untrusted" and v.get("form") == "direct" for v in viols), \
    f"(a) 直接更新の violation が出ていない: {r}"
assert r.get("seeded") is True, f"(a) seeded が True でない: {r}"
c = r.get("conclusion", "")
assert "不達" not in c and not c.startswith("シードなし"), f"(a) 「不達」系結論になっている: {c}"
assert c.startswith("違反あり"), f"(a) 「違反あり」結論でない: {c}"
assert r.get("unknown_arms") == [], f"(a) 解析可能な形が unknown 化: {r['unknown_arms']}"
print("PASS (a) 直接更新 TRUE 源 → violation、不達と言わない")
'

# ---------------------------------------------------------------------------
# (b) 最小正当モデル: 全 TRUE 源腕が PR アトム（case 内）または family 参照
#     （direct 更新）→ violation ゼロ。
# ---------------------------------------------------------------------------
cat > "$TMP/b_ok_gated.smv" <<'SMV'
MODULE main
VAR
  event_r0 : {v70756c6c5f70757368, v70756c6c5f72657175657374};
  u_untrusted : boolean;
  untrusted_saved : boolean;
ASSIGN
  init(event_r0) := v70756c6c5f70757368;
  init(u_untrusted) := FALSE;
  init(untrusted_saved) := FALSE;
  next(event_r0) := case
    TRUE : event_r0;
  esac;
  next(u_untrusted) := case
    event_r0 = v70756c6c5f72657175657374 : TRUE;
    TRUE : u_untrusted;
  esac;
  next(untrusted_saved) := u_untrusted | untrusted_saved;
SMV
run_check "$TMP/b_ok_gated.smv" | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r.get("unseeded_true_sources") == [], f"(b) violation が出るべきでない: {r}"
assert r.get("unknown_arms") == [], f"(b) 解析可能な形が unknown 化: {r}"
assert r.get("family_size") == 2, f"(b) family が 2 つでない: {r}"
print("PASS (b) PR ゲート腕 + family 参照 direct → violation ゼロ")
'

# ---------------------------------------------------------------------------
# (c) (a) を case 形で書いたもの（v1 実装でも拾える形）→ violation 再確認。
# ---------------------------------------------------------------------------
cat > "$TMP/c_case_violation.smv" <<'SMV'
MODULE main
VAR
  u_untrusted : boolean;
  x : 0..1;
ASSIGN
  init(u_untrusted) := FALSE;
  init(x) := 0;
  next(u_untrusted) := case
    x = 1 : TRUE;
    TRUE : u_untrusted;
  esac;
  next(x) := x;
SMV
run_check "$TMP/c_case_violation.smv" | python3 -c '
import json, sys
r = json.load(sys.stdin)
viols = r.get("unseeded_true_sources", [])
assert any(v["var"] == "u_untrusted" and v.get("form") == "case" for v in viols), \
    f"(c) case 形の violation が出ていない: {r}"
c = r.get("conclusion", "")
assert "不達" not in c and not c.startswith("シードなし"), f"(c) 「不達」系結論になっている: {c}"
assert r.get("unknown_arms") == [], f"(c) 正常 case が unknown 化: {r}"
print("PASS (c) case 形 TRUE 源 → violation（v1 互換の拾い方）")
'

# ---------------------------------------------------------------------------
# (d) 解析不能な更新形（`esac ;` の空白崩れ）→ unknown_arms 非空、
#     conclusion は「不定」で「不達」とは言わない（fail-safe）。
# ---------------------------------------------------------------------------
cat > "$TMP/d_unknown_form.smv" <<'SMV'
MODULE main
VAR
  u_untrusted : boolean;
ASSIGN
  init(u_untrusted) := FALSE;
  next(u_untrusted) := case
    TRUE : u_untrusted;
  esac ;
SMV
run_check "$TMP/d_unknown_form.smv" | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert len(r.get("unknown_arms", [])) >= 1, f"(d) 解析不能形が unknown 化していない: {r}"
c = r.get("conclusion", "")
assert c.startswith("不定"), f"(d) 「不定」結論でない: {c}"
assert "不達" not in c and not c.startswith("シードなし"), f"(d) 「不達」系結論になっている: {c}"
print("PASS (d) 解析不能形 → unknown_arms、conclusion=不定")
'

# (e) family 変数が偽のときに真になる腕は、参照の有無だけでは判定できない。
cat > "$TMP/e_negated_family.smv" <<'SMV'
MODULE main
VAR
  u_untrusted : boolean;
ASSIGN
  init(u_untrusted) := FALSE;
  next(u_untrusted) := case
    !u_untrusted : TRUE;
    TRUE : u_untrusted;
  esac;
SMV
run_check "$TMP/e_negated_family.smv" | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r["seeded"] is None, r
assert r["conclusion"].startswith("不定"), r
print("PASS (e) 否定された family 参照 → 到達性は未判定")
'

echo "ALL SELFTESTS PASSED"
