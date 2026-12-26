"""Retain the 15-minute censoring, and separately rerun the original direct queries."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v519"))
from recover519 import (
    check_layout,
    encode,
    group,
    load,
    measure,
    read,
    registered,
    require,
    sha,
    tools,
)

SUBSET = ("0012-always", "0012-free", "1249-free", "0125-free")


def check(doc, compare):
    require(
        doc["plan"] == sha((D / "plan.md").read_bytes())
        and doc["tools"] == tools()
        and doc["rows"].keys() == set(SUBSET),
        "plan",
    )
    if compare:
        direct = load(V / "v519/rest.json.gz")["rows"]
        reduced = load(V / "v521/large.json.gz")["rows"]
    answers = matches = 0
    for n in SUBSET:
        r = doc["rows"][n]
        _, _, _, digest, q = registered()[n]
        require(r["inputs"] == digest and r["elapsed_ms"] > 0 and r["rss_bytes"] > 0, n)
        check_layout(r, "layout")
        if compare:
            x, y = direct[n], reduced[n]
            require(
                x["unknown"] == "timeout"
                and "positive" not in x
                and all(
                    r[t] == x[t] == y[t] for t in ("raw", "mapping", "model", "inputs")
                ),
                n,
            )
            if "layout" in r:
                require(r["layout"] == x["layout"] == y["stages"][0]["layout"], n)
        if "unknown" in r:
            require("positive" not in r and (r["exit"] or r["timeout"]), n)
        else:
            require(not r["timeout"] and not r["exit"] and r["positive"] == q, n)
            answers += len(q)
            if compare and "positive" in y:
                require(r["positive"] == y["positive"], n)
                matches += len(q)
        print(n, r.get("unknown", "complete"), r["elapsed_ms"], flush=True)
    print("accepted", answers, "matched", matches)


def run(root, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == tools(),
        "tools",
    )
    args = group("rest")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                SUBSET,
                pool.map(
                    lambda n: measure(root, b, n, args[n], audit, limit=7200), SUBSET
                ),
                strict=True,
            )
        )
    doc = {"plan": sha((D / "plan.md").read_bytes()), "tools": tools(), "rows": rows}
    path = root / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(doc))
    require(read(path.read_bytes()) == doc, "audit")
    check(doc, False)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read((D / "results.json").read_bytes()), True)
    else:
        d, b, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "args")
        run(Path(d), Path(b).resolve(), bool(flags))
