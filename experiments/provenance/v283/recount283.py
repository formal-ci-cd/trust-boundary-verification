"""Keep aggregate outcomes once per input; keep selected outcomes once per generation."""

import json
import sys
from pathlib import Path

from compare283 import PIN, design, frozen, read, require, score, sha

P = Path(__file__).parent


def pack(raw):
    data = read(raw)
    require(data["pin"] == PIN, "panel")
    h = {"pin": PIN, "tools": data["tools"], "source": sha(raw)}
    table = {}
    for name, v, *_ in data["rows"]:
        k, i = name.rsplit("-", 1)
        rec = table.setdefault(k, [v[15:]])
        require(len(rec) == int(i) + 1 and rec[0] == v[15:], "order or aggregate")
        rec.append(v[:15])
    return (
        "\n".join(
            json.dumps(r, separators=(",", ":"))
            for r in [h, *([k, *v] for k, v in table.items())]
        )
        + "\n"
    ).encode()


def recount(raw):
    h, *body = raw.splitlines()
    meta = read(h)
    ref = design()
    require(
        meta["pin"] == sha(frozen(ref)) == PIN and len(body) == len(ref), "registry"
    )
    rows = []
    totals = [0] * 15
    for line in body:
        k, a, *b = read(line)
        require(
            len(b) == len(ref[k]["expected"]) and len(a) == 15 and set(a) <= {"0", "1"},
            k,
        )
        totals = [x + int(y) for x, y in zip(totals, a, strict=True)]
        rows.extend([f"{k}-{i}", v + a] for i, v in enumerate(b))
    summary = score(rows, ref, False)
    require(not summary["unknown"] and not summary["changed"], "prior comparison")
    return {
        "hash": sha(raw),
        "aggregate_once": totals,
        "pairs": len(body),
        "trial": summary,
    }


if __name__ == "__main__":
    path = P / "answers.jsonl"
    summary = P / "summary.json"
    if len(sys.argv) > 1:
        data = pack(Path(sys.argv[1]).read_bytes())
        result = recount(data)
        with path.open("xb") as f:
            f.write(data)
        with summary.open("xb") as f:
            f.write(frozen(result))
    result = recount(path.read_bytes())
    require(summary.read_bytes() == frozen(result), "report")
    print(
        result["pairs"], result["aggregate_once"], result["trial"]["counts"]["judged"]
    )
