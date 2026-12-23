"""Verify the compact per-property ledger against the frozen comparison panel."""

import sys
from pathlib import Path

from check228 import encode, manifest, read, require, save, sha, summarize

P = Path(__file__).parent


def pack(src):
    ref = manifest()
    rows = read((src / "rows.json").read_bytes())
    tools = read((src / "tools.json").read_bytes())
    require(tools["plan"] == sha(encode(ref)), "panel")
    summary = summarize(rows, ref)
    require(
        read((src / "summary.json").read_bytes()) == summary, "inconsistent summary"
    )
    out = {}
    for k, r in rows.items():
        require(
            len(r["answers"]) == r["count"] == len(r["ms"]) and not r["errors"],
            "unanswered",
        )
        out[k] = [
            r["model"],
            "".join("1" if r["answers"][n] else "0" for n in sorted(r["answers"])),
            r["ms"],
        ]
    return {"tools": tools, "rows": out, "summary": summary}


def verify(blob):
    ref = manifest()
    require(
        blob["tools"]["plan"] == sha(encode(ref)) and ref.keys() == blob["rows"].keys(),
        "binding",
    )
    out = {}
    for k, (model, bits, times) in blob["rows"].items():
        require(
            len(model) == 64
            and not set(bits) - set("01")
            and len(times) == len(bits)
            and min(times) > 0,
            "row",
        )
        out[k] = {
            "answers": dict(
                zip(sorted(ref[k]["expected"]), [x == "1" for x in bits], strict=True)
            ),
            "errors": {},
        }
    summary = summarize(out, ref)
    require(summary == blob["summary"], "tally")
    return summary


if __name__ == "__main__":
    path = P / "results.json"
    if len(sys.argv) > 1:
        x = pack(Path(sys.argv[1]))
        verify(x)
        if "--record" in sys.argv:
            save(path, x)
        prior = read(path.read_bytes())
        require(
            all(r[:2] == prior["rows"][k][:2] for k, r in x["rows"].items()),
            "model or answer",
        )
    print(verify(read(path.read_bytes())))
