#!/usr/bin/env python3
"""シード補題の機械検査: 未信頼 taint 系の真ソースが存在するかを構文で判定する。

意味: 追跡済み SMV モデルで、次の各変数は初期値 FALSE で、TRUE になる唯一の
道は (a) PR イベント比較（`event_rN = v70756c6c5f72657175657374[...]`）または
(b) 系内の別変数の TRUE 依存、のいずれかである。すべてのイベント域が PR を
含まなければ、归纳不変条件「系の全変数 FALSE」が 1 遷移で閉じる（シード補題）。
したがって untrusted_saved / untrusted_transfer / untrusted_use /
privileged_untrusted_use / privileged_untrusted_download /
possible_privileged_untrusted_use は全到達可能状態で作動しない。

使い方の詳細は同ディレクトリの README.md。出力は JSON。
"""
import json
import re
import sys

PR_ATOM = "v70756c6c5f72657175657374"          # pull_request
PR_TARGET_ATOM = "v70756c6c5f726571756573745f746172676574"  # pull_request_target
LATCHES = {
    "untrusted_saved",
    "untrusted_transfer",
    "untrusted_use",
    "privileged_untrusted_use",
    "possible_privileged_untrusted_use",
    "privileged_untrusted_download",
}

NEXT_BLOCK = re.compile(r"next\((\w+)\) := case\n(.*?)\n\s*esac;", re.S)
DECL = re.compile(r"^\s*(event_r\d+) : \{([^}]*)\};", re.M)
INIT = re.compile(r"init\((\w+)\) := (\w+);")


def split_arms(case_body):
    """case..esac の本体を行ベースのアーム列へ。生成 SMV は 1 行 1 アーム。"""
    arms = []
    for line in case_body.splitlines():
        line = line.strip()
        if not line:
            continue
        assert line.endswith(";"), f"想定外のケース行: {line[:80]}"
        cond, _, result = line[: -1].rpartition(" : ")
        arms.append((cond.strip(), result.strip()))
    return arms


def contains_family(expr, fam, famre=None):
    if famre is None:
        famre = re.compile(r"\b(" + "|".join(map(re.escape, sorted(fam))) + r")\b")
    return famre.search(expr) is not None


def pr_gated(expr):
    return PR_ATOM in expr or PR_TARGET_ATOM in expr


def check(path):
    src = open(path, errors="replace").read()
    blocks = {m.group(1): m.group(2) for m in NEXT_BLOCK.finditer(src)}
    fam = {n for n in blocks if n.endswith("_untrusted")} | (LATCHES & set(blocks))
    if not fam:
        return {"file": path, "error": "taint 系の変数がみつからない"}
    domains = {d.group(1): set(d.group(2).split(", ")) for d in DECL.finditer(src)}
    pr_events = {
        e
        for e, dom in domains.items()
        if PR_ATOM in dom or PR_TARGET_ATOM in dom
    }
    inits = dict(INIT.findall(src))
    init_bad = sorted(v for v in fam if inits.get(v) != "FALSE")
    violations = []
    famre = re.compile(r"\b(" + "|".join(map(re.escape, sorted(fam))) + r")\b")
    for var in sorted(fam):
        for cond, result in split_arms(blocks[var]):
            if result == "FALSE":
                continue
            if result == var:  # 定値（latch の stutter 腕）
                continue
            guarded = pr_gated(cond) or pr_gated(result)
            refs = contains_family(cond, fam, famre) or contains_family(result, fam, famre)
            if not (guarded or refs):
                violations.append(
                    {"var": var, "cond": cond[:200], "result": result[:200]}
                )
    seeded = bool(pr_events) or bool(violations)
    return {
        "file": path,
        "family_size": len(fam),
        "init_all_false": not init_bad,
        "init_bad": init_bad,
        "pr_events": sorted(pr_events),
        "unseeded_true_sources": violations,
        "seeded": seeded,
        "conclusion": (
            "PR シードあり: 補題不适用（taint は実際に発生しうる）"
            if pr_events
            else (
                "違反あり: TRUE の非シード由来源を調査要"
                if violations
                else "シードなし: 不変条件 ∧(全変数 FALSE) が 1 遷移で閉じる。"
                "untrusted 系 latch は全到達可能状態で不達"
            )
        ),
        "invariant_vars": sorted(fam),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        r = check(p)
        inv = r.pop("invariant_vars", [])
        print(json.dumps(r, ensure_ascii=False))
        if inv:
            with open(p + ".invariant.txt", "w") as f:
                f.write(" | ".join(inv) + "\n")
