"""Check identity of the linked CLI tests using stable per-input keys."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v233"), str(V / "v229")]
from recount229 import store
from recount233 import DECISIONS, FIELDS, MODES, need, read, summarize

P = Path(__file__).parent


def compare(data):
    rows = data["rows"]
    stats = summarize(rows)
    prev = V / "v233/agreement.jsonl"
    first, *lines = prev.read_bytes().splitlines()
    header = read(first)
    need(
        header["order"] == list(MODES) and header["columns"] == list(FIELDS), "columns"
    )
    need(data["meta"]["solver"] == header["meta"]["solver"], "solver")
    need(
        header["counts"].get("unknown", 0) == 0 and header["counts"]["different"] == 0,
        "baseline",
    )
    paired = 0
    differences = []
    keys = set()
    for line in lines:
        k, marks, _ = read(line)
        need(k not in keys and k in rows, k)
        keys.add(k)
        for tag, bits in zip(MODES, marks, strict=True):
            if "unknown" in rows[k][tag]:
                continue
            a = rows[k][tag]["answers"]
            need(set(bits) <= set("01"), "base")
            for col, bit in zip(FIELDS, bits, strict=True):
                paired += 1
                if a[col] != (bit == "1"):
                    differences.append([k, tag, col])
    need(keys == rows.keys() and paired == stats["full_answers"], "matched ids")
    return {
        "settings": len(keys),
        "modes": list(MODES),
        "branch_names": DECISIONS,
        "statistics": stats,
        "previous_differences": differences,
        "meta": data["meta"],
    }


if __name__ == "__main__":
    info = P / "results.json"
    if "--record" in sys.argv:
        store(info, compare(read(Path(sys.argv[1]).read_bytes())))
    summary = read(info.read_bytes())
    if len(sys.argv) > 1:
        need(summary == compare(read(Path(sys.argv[1]).read_bytes())), "recount")
    print(summary["statistics"], "diff", len(summary["previous_differences"]))
