"""Blocked repeat measurements. Never substitute a timeout for a runtime."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v420"))
from tuning420 import (
    BASE,
    CONF,
    SIZES,
    dump,
    one,
    panel,
    read,
    require,
    sha,
    source,
    validate,
)

SCHEDULE = (22, 31, 31, 22, 31, 22, 22, 31)


def design(i):
    n = SCHEDULE[i]
    g = "medium" if n == 22 else "holdout"
    rep = SCHEDULE[:i].count(n)
    modes = list(CONF)
    modes = modes[rep:] + modes[:rep]
    keys = panel(g, modes)
    order = [k for k in keys]
    if rep % 2:
        order = [name for p in range(0, 8, 2) for name in [order[p + 1], order[p]]]
    return g, keys, order


def check(block, i):
    g, _, order = design(i)
    require(
        block["submitted"] == order
        and block["index"] == i
        and 0 <= block["start_span_ms"] < 30000,
        "block identity",
    )
    validate(block["data"], g, list(CONF))


def summary(blocks):
    require(len(blocks) == 8, "rounds")
    for i, blk in enumerate(blocks):
        check(blk, i)
    total = 0
    table = [
        "# 第421回　8試行ずつ同時投入した4反復",
        "",
        "K/R別，方式別に各4測定．時間は秒，ピークRSSはMiB．既定との比は同じ回の同じ入力で対にして計算した．",
        "",
        "|入力|方式|完了|実時間 最小／中央値／最大|CPU中央値|RSS中央値|既定／今回の中央値|既定より短い対|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for n in (22, 31):
        batches = [b["data"]["rows"] for i, b in enumerate(blocks) if SCHEDULE[i] == n]
        for arm in "KR":
            k = f"{n}-wide-{arm}"
            for mode in CONF:
                tag = k + "_" + mode
                rows = [r[tag] for r in batches if "answers" in r[tag]]
                total += len(rows)
                ratio = [
                    r[k + "_base"]["elapsed_ms"] / r[tag]["elapsed_ms"]
                    for r in batches
                    if "answers" in r[tag] and "answers" in r[k + "_base"]
                ]
                times = [r["elapsed_ms"] / 1000 for r in rows]
                metrics = ["—"] * 3
                if rows:
                    metrics = [
                        " ／ ".join(f"{fn(times):.2f}" for fn in (min, median, max)),
                        f"{median(r['cpu_ms'] / 1000 for r in rows):.2f}",
                        f"{median(r['rss_bytes'] / 2**20 for r in rows):.1f}",
                    ]
                effect = (
                    ["—", "—"]
                    if not ratio or mode == "base"
                    else [
                        f"{median(ratio):.3f}",
                        f"{sum(x > 1 for x in ratio)}/{len(ratio)}",
                    ]
                )
                table.append(
                    "|" + "|".join([k, mode, f"{len(rows)}/4", *metrics, *effect]) + "|"
                )
    table += [
        "",
        f"完了 {total}/64．確認した延べ回答 {total * 29}．各組内で実行準備を始めた時刻の開きは最大 {max(b['start_span_ms'] for b in blocks):.1f} ms．",
    ]
    return "\n".join(table) + "\n"


def main(root, refs, models, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    require(solver == source()["tools"][1], "solver")
    if not audit:
        root.mkdir()
    blocks = []
    for i in range(len(SCHEDULE)):
        g, keys, order = design(i)
        wd = root / str(i)
        if not audit:
            wd.mkdir()
        limit = SIZES[g][1]

        def work(name, wd=wd, keys=keys, limit=limit):
            start = time.monotonic()
            return name, start, one(wd / name, refs, models, *keys[name], limit, audit)

        with ThreadPoolExecutor(8) as pool:
            obs = list(pool.map(work, order))
        starts = [s for _, s, _ in obs]
        doc = {
            "source": BASE,
            "limit": limit,
            "solver": solver,
            "rows": {k: r for k, _, r in obs},
        }
        path = wd / "block.json"
        b = {"index": i, "submitted": order, "data": doc}
        if not audit:
            dump(
                path,
                {**b, "start_span_ms": round(1000 * (max(starts) - min(starts)), 3)},
            )
        block = read(path.read_bytes())
        require({k: block[k] for k in b} == b, "repeat")
        check(block, i)
        blocks.append(block)
    if not audit:
        dump(root / "results.json", blocks)
    require(read((root / "results.json").read_bytes()) == blocks, "archive")


if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1:] == ["--write"]:
        text = summary(read((D / "results.json").read_bytes()))
        if "--write" in sys.argv:
            with (D / "table.md").open("x") as f:
                f.write(text)
        require((D / "table.md").read_text() == text, "table")
    else:
        main(*map(Path, sys.argv[1:4]), "--audit" in sys.argv)
