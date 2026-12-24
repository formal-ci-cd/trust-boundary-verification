"""Report the fixed 1-question and 29-question cohorts separately."""

import argparse
from collections import Counter
from pathlib import Path
from statistics import median

from progress332 import ALL_MODES, FIELDS, MODES, read, require, sha, status, verify

P = Path(__file__).resolve().parent
PIN = "6a1976d2e4cdb14f3669bb4b2479b67bc1f8d1c53c031be384eef3481408a2e5"
PAIRS = (("grouped", "single", 1), ("full", "compact", 29))


def interim():
    raw = (P / "interim.json").read_bytes()
    require(sha(raw) == PIN, "changed interim")
    return read(raw)


def check(out, complete=False, direct=False):
    verify(out, complete, direct)
    pinned = interim()
    for k, row in out["rows"].items():
        old = pinned["rows"][k]
        fixed = FIELDS - {"build_ms"} if direct else FIELDS | {"supplement"}
        require(all(old[f] == row[f] for f in fixed), "source setup")
        for mode in ALL_MODES:
            if not direct and not old[mode].get("pending"):
                require(row[mode] == old[mode], "changed finished trial")
            if not direct and old[mode].get("started"):
                require(row[mode].get("started", True), "lost start")
            if mode not in MODES and "probe" in row[mode]:
                probe = row[mode]["probe"]
                require(
                    probe != row["probe"] and old[mode].get("probe", probe) == probe,
                    "29-question probe",
                )
        if "probe" in row["full"]:
            require(
                row["full"]["probe"] != row["compact"].get("probe"), "paired probes"
            )


def stat(xs, scale=1):
    return f"{median(xs) / scale:.3f}" if xs else "—"


def trials(rows, mode):
    return [x[mode] for x in rows.values() if status(x[mode]) == "answered"]


def pair(rows, left, right):
    field = "reachable" if left in MODES else "answers"
    paired = [
        (r[left], r[right])
        for r in rows.values()
        if status(r[left]) == status(r[right]) == "answered"
    ]
    require(all(a[field] == b[field] for a, b in paired), "paired disagreement")
    return paired


def prep_total(trial):
    return trial["projection_ms"] + trial["order_check_ms"] + trial["elapsed_ms"]


def render(out):
    rows = out["rows"]
    origin = "補完なし40試行" if "origin" in out else "元の29試行＋補完11試行"
    lines = [
        f"第316回の来歴は{origin}．時間比は同じ設定の左の時間を右の時間で割った値．"
    ]

    def put(*values):
        lines.append("|" + "|".join(map(str, values)) + "|")

    def table(names):
        if lines:
            lines.append("")
        put(*names.split())
        put(*(["---"] * len(names.split())))

    table(
        "問数 方式 回答済み 未完了 未開始 unknown 検査本体中央値（秒） 最大RSS（MiB）"
    )
    reasons = Counter()
    for a, b, q in PAIRS:
        for m in (a, b):
            rs = trials(rows, m)
            counts = Counter(status(row[m]) for row in rows.values())
            reasons.update(
                (m, row[m]["unknown"]) for row in rows.values() if "unknown" in row[m]
            )
            put(
                q,
                m,
                len(rs),
                counts["pending"],
                counts["not_started"],
                len(rows) - len(rs) - counts["pending"] - counts["not_started"],
                stat([r["elapsed_ms"] for r in rs], 1000),
                f"{max(r['rss_bytes'] for r in rs) / (1 << 20):.1f}" if rs else "—",
            )
    if reasons:
        lines.extend(
            [
                "",
                "unknownの内訳　"
                + "，".join(
                    f"{m}/{reason} {count}件"
                    for (m, reason), count in sorted(reasons.items())
                ),
            ]
        )
    table(
        "問数 左／右 送信job数 両回答／対象 一致回答数 左中央値（秒） 右中央値（秒） 時間比中央値 最小〜最大"
    )
    sizes = sorted({int(k.partition("-")[0]) for k in rows})
    for a, b, q in PAIRS:
        for size in [None, *sizes]:
            group = {
                k: r
                for k, r in rows.items()
                if size is None or k.startswith(str(size) + "-")
            }
            ps = pair(group, a, b)
            ratios = [x["elapsed_ms"] / y["elapsed_ms"] for x, y in ps]
            put(
                q,
                f"{a}／{b}",
                size or "全体",
                f"{len(ps)}/{len(group)}",
                q * len(ps) if ps else "—",
                stat([x["elapsed_ms"] for x, _ in ps], 1000),
                stat([y["elapsed_ms"] for _, y in ps], 1000),
                stat(ratios),
                f"{min(ratios):.3f}〜{max(ratios):.3f}" if ps else "—",
            )
    table("準備・内訳 対象数 中央値（ms）")
    put("主入力の共通変換", len(rows), stat([r["build_ms"] for r in rows.values()]))
    for m in ("full", "compact"):
        rs = trials(rows, m)
        for label, key in (
            ("射影処理", "projection_ms"),
            ("変数順の生成・照合", "order_check_ms"),
        ):
            put(f"{m} {label}", len(rs), stat([r[key] for r in rs]))
    rs = trials(rows, "single")
    for label, key in (("前提検査", "domain"), ("式の検査", "query")):
        put(f"single 本体内の{label}", len(rs), stat([1000 * r[key] for r in rs]))
    table(
        "29問の両回答だけ 対数 full中央値（ms） compact中央値（ms） full／compact時間比中央値"
    )
    both = pair(rows, "full", "compact")
    put(
        "射影＋変数順＋本体",
        len(both),
        stat([prep_total(x) for x, _ in both]),
        stat([prep_total(y) for _, y in both]),
        stat([prep_total(x) / prep_total(y) for x, y in both]),
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=P / "interim.json")
    parser.add_argument("--complete", action="store_true")
    parser.add_argument("--direct", action="store_true")
    args = parser.parse_args()
    data = read(args.path.read_bytes())
    check(data, args.complete, args.direct)
    print(render(data))
