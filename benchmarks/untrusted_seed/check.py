#!/usr/bin/env python3
"""未信頼由来の変数を抽出し、初期値と更新式を構文で点検する。

出力する不変条件は NuSMV に渡す候補である。変数名の出現から式の真偽は
確定できないため、構文検査に指摘がなくても到達性は未判定とする。
使い方は同ディレクトリの README.md を参照する。
"""
import json
import re
import sys

CHECKER_VERSION = "3"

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

NEXT_BLOCK = re.compile(r"next\((\w+)\)\s*:=\s*case\n(.*?)\n\s*esac;", re.S)
# 単行直接更新。`:= case` で始まるものは除く（case ブロックは NEXT_BLOCK 側で扱う）。
DIRECT = re.compile(r"next\((\w+)\)\s*:=\s+(?!case\b)([^;\n]*);")
# すべての next(...) := 出現。このうち上のどちらにも乗らないものは UNKNOWN。
NEXT_ANY = re.compile(r"next\((\w+)\)\s*:=")
DECL = re.compile(r"^\s*(event_r\d+) : \{([^}]*)\};", re.M)
INIT = re.compile(r"init\((\w+)\)\s*:=\s*(\w+);")
COMMENT = re.compile(r"--[^\n]*")


def split_arms(case_body):
    """case..esac の本体を行ベースのアーム列へ。生成 SMV は 1 行 1 アーム。

    想定外の形状（行末 `;` なし = 複数行アームや入れ子 case の残骸など）は
    ValueError。呼び出し側で UNKNOWN として扱う（クラッシュも「OK」もしない）。
    """
    arms = []
    for line in case_body.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.endswith(";"):
            raise ValueError(f"想定外のケース行: {line[:80]}")
        cond, sep, result = line[: -1].rpartition(" : ")
        if sep != " : ":
            raise ValueError(f"想定外のケース行（' : ' 区切りなし）: {line[:80]}")
        arms.append((cond.strip(), result.strip()))
    return arms


def contains_family(expr, fam, famre=None):
    if famre is None:
        famre = re.compile(r"\b(" + "|".join(map(re.escape, sorted(fam))) + r")\b")
    return famre.search(expr) is not None


def pr_gated(expr):
    return PR_ATOM in expr or PR_TARGET_ATOM in expr


def collect_updates(src):
    """src 内の全 next(...) := を forms / unknown に仕分ける。

    forms: var -> [(kind, payload)]、kind は "case"（payload=arms）または
    "direct"（payload=右辺式文字列）。
    どちらの正規形にも乗らない出現と、ケース本体のパース失敗は unknown に
    入れる（fail-safe: その変数は解析不能として結論側で「不定」扱いになる）。
    同じ var への重複 next 代入（SMV として異常）も unknown に記録する。
    """
    case_starts = {m.start(): (m.group(1), m.group(2)) for m in NEXT_BLOCK.finditer(src)}
    direct_starts = {m.start(): m.group(2).strip() for m in DIRECT.finditer(src)}
    forms = {}
    unknown = []
    for m in NEXT_ANY.finditer(src):
        start, var = m.start(), m.group(1)
        if start in case_starts:
            try:
                arms = split_arms(case_starts[start][1])
            except ValueError as e:
                unknown.append(
                    {
                        "var": var,
                        "kind": "case_body_unparsable",
                        "detail": str(e)[:160],
                        "snippet": src[start : start + 160].replace("\n", " ⏎ "),
                    }
                )
                continue
            forms.setdefault(var, []).append(("case", arms))
        elif start in direct_starts:
            forms.setdefault(var, []).append(("direct", direct_starts[start]))
        else:
            unknown.append(
                {
                    "var": var,
                    "kind": "next_form_unparsed",
                    "snippet": src[start : start + 160].replace("\n", " ⏎ "),
                }
            )
    for var, kinds in sorted(forms.items()):
        if len(kinds) > 1:
            unknown.append(
                {"var": var, "kind": "duplicate_next_assignment", "count": len(kinds)}
            )
    return forms, unknown


def check(path):
    src = COMMENT.sub("", open(path, errors="replace").read())
    forms, unknown_arms = collect_updates(src)
    # fam は解析できた更新名だけでなく、解析不能（unknown）に落ちた更新名も含める。
    # さもないと「更新形が壊れた taint 変数」が family に入りもせず error に化ける。
    def _is_fam(name):
        return name.endswith("_untrusted") or name in LATCHES

    fam = {v for v in forms if _is_fam(v)} | {
        u["var"] for u in unknown_arms if _is_fam(u["var"])
    }
    if not fam:
        return {
            "file": path,
            "checker_version": CHECKER_VERSION,
            "error": "taint 系の変数がみつからない",
            "unknown_arms": unknown_arms,
        }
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
        for kind, payload in forms.get(var, []):
            if kind == "case":
                for cond, result in payload:
                    if result == "FALSE":
                        continue
                    if result == var:  # 定値（latch の stutter 腕）
                        continue
                    guarded = pr_gated(cond) or pr_gated(result)
                    refs = contains_family(cond, fam, famre) or contains_family(
                        result, fam, famre
                    )
                    if not (guarded or refs):
                        violations.append(
                            {
                                "var": var,
                                "form": "case",
                                "cond": cond[:200],
                                "result": result[:200],
                            }
                        )
            else:  # direct: `next(var) := <式>;`
                expr = payload
                if expr == "FALSE" or expr == var:
                    continue
                if pr_gated(expr) or contains_family(expr, fam, famre):
                    continue
                violations.append(
                    {"var": var, "form": "direct", "cond": "", "result": expr[:200]}
                )
    # 宣言のみ（更新が一度も現れない）family 名は fam に入れない＝違反にしない。
    # 初期 FALSE の定数 FALSE 変数として無害だから（判定は NuSMV ログ側で担保）。
    seeded = True if pr_events or violations or init_bad else None
    if unknown_arms and not (pr_events or violations or init_bad):
        conclusion = (
            "不定（補助検査が全更新形を解析できず。NuSMV ログで確認要）"
        )
    elif pr_events:
        conclusion = "PR シードあり: 補題不适用（taint は実際に発生しうる）"
    elif init_bad:
        conclusion = "違反あり: init が FALSE でない family 変数あり（調査要）"
    elif violations:
        conclusion = "違反あり: TRUE の非シード由来源を調査要"
    else:
        conclusion = "不定: 構文上の指摘なし。候補の不変条件を NuSMV で検査する"
    return {
        "file": path,
        "checker_version": CHECKER_VERSION,
        "family_size": len(fam),
        "init_all_false": not init_bad,
        "init_bad": init_bad,
        "pr_events": sorted(pr_events),
        "unseeded_true_sources": violations,
        "unknown_arms": unknown_arms,
        "seeded": seeded,
        "conclusion": conclusion,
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
