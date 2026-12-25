"""Check the two CLI reclassifications and render the final paired measurements."""

from summarize332 import P, read, require, sha, check, render, pair


def complete():
    before = (P / "results.json").read_bytes()
    after = (P / "complete.json").read_bytes()
    require(
        sha(before)
        == "70dc0d3efc9ba3dca5af33d039ad82bf167838c6d7d1fbbdb61a004b119d7958"
        and sha(after)
        == "f8807cd55e4010ae6ce4b05db4466246f51b013fe6180d94fc86471612d5e8fa",
        "records",
    )
    src, dst = read(before), read(after)
    check(dst, complete=True)
    src["counts"]["single/timeout"] = src["counts"].pop("single/response")
    for k in "KR":
        row = src["rows"]["48-wide-" + k]
        r = row["single"]
        raw = (P / (k + "-single.log")).read_bytes()
        tail = "エラー: timeout\n".encode()
        require(
            raw.endswith(tail)
            and sha(raw) == r["log"]
            and r["exit"] == 1
            and r["unknown"] == "response"
            and r["timeout"] is False,
            "combined output",
        )
        d = read(raw.removesuffix(tail))
        require(
            d["status"] == "timeout"
            and d["formula_value"] is None
            and d["model_sha256"] == row["model"]
            and d["map_sha256"] == row["map"]
            and d["expression"] == row["expr"]
            and d["total"] is True
            and d["ctl_initial_states_nonempty"] is True,
            "timeout",
        )
        r.update(
            unknown="timeout", domain=d["domain_seconds"], query=d["query_seconds"]
        )
    require(src == dst, "unexpected change")
    rows = dst["rows"]
    require(
        len(pair(rows, "grouped", "single")) == 18
        and len(pair(rows, "full", "compact")) == 16,
        "pairs",
    )
    lines = [
        render(dst),
        "",
        "## 12時間打切りの試行（完了試行の中央値から除外）",
        "",
        "|設定|方式|時間（秒）|最大RSS（MiB）|",
        "|---|---|---:|---:|",
    ]
    for name, row in sorted(rows.items()):
        for m in ("single", "full"):
            r = row[m]
            if "unknown" in r:
                require(r["unknown"] == "timeout", "reason")
                lines.append(
                    f"|{name}|{m}|{r['elapsed_ms'] / 1000:.2f}|{r['rss_bytes'] / 2**20:.2f}|"
                )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import sys

    doc = complete()
    if sys.argv[1:] == ["--print"]:
        print(doc, end="")
    else:
        require(doc == (P / "tables.md").read_text(), "tables")
        print("18/18 single and 464/464 paired CTL answers agree. Six timeouts.")
