"""Bind decomposed question results to the original eight ordered expressions."""

import sys
from collections import Counter
from pathlib import Path

from byquestion import V, larger, probe, read, record, require, sha, trial

sys.path.insert(0, str(V / "v194"))
from factor import parse_results

P = Path(__file__).parent
NAMES = [
    "保存",
    "復元",
    "権限付き復元",
    "Cに到達",
    "Cから復元ありの終了",
    "Cから復元なしの終了",
    "同じCから両方",
    "同じDから両方",
]


def raw_result(wd, i, v, parent):
    original = (parent / "original.smv").read_bytes()
    require(sha(original) == v["original"], "identity")
    text, labels = probe(original.decode(), i)
    require(
        (wd / "probe.smv").read_bytes() == text.encode()
        and v["formula"] == labels[1]
        and sha(text.encode()) == v["single"],
        "query",
    )
    rec = trial(
        wd,
        ["NuSMV", "-dynamic", "-df", "-dcx", "-coi", "probe.smv"],
        "run",
        900,
        True,
        None,
    )
    check = parse_results(rec, (wd / "run.log").read_text(errors="replace"), labels)
    require(
        all(check[k] == v[k] for k in check)
        and rec["exit"] == v["exit"]
        and rec["timeout"] == v["timeout"],
        "reparse",
    )


def score(rows, d=None, previous=None):
    ref = larger()
    prev = read(V / "v213/rows.json")
    sig = read(V / "v219/results.json")
    keys = ["31-different", "31-same"]
    require(
        rows.keys() == {f"{k}-{i}" for k in keys for i in range(1, 9) if i != 2},
        "population",
    )
    counts = Counter()
    for i, name in enumerate(NAMES, 1):
        cells = [str(i), name]
        for k in keys:
            if i == 2:
                trial = sig[k]["coi"]
                original = sig[k]["original"]
            else:
                trial = rows[f"{k}-{i}"]
                original = trial["original"]
                if d:
                    raw_result(d / f"{k}-{i}", i, trial, previous / k)
            require(
                prev[k]["support"]["status"] == "ok"
                and original == prev[k]["probes"]["queries"],
                "support",
            )
            expected = ref[k]["expected"][i - 1]
            if trial["status"] == "ok":
                require(
                    trial["exit"] == 0
                    and not trial["timeout"]
                    and trial["answers"] == [expected],
                    "answer",
                )
                status = "可" if expected else "不可"
            else:
                require(trial["answers"] is None, "unanswered")
                status = trial["status"]
            counts[k + "_" + trial["status"]] += 1
            cells.append(
                f"{status} {trial['ms'] / 1000:.2f} ({trial['rss'] / 2**20:.1f})"
            )
        print("|" + "|".join(cells) + "|")
    return counts


if __name__ == "__main__":
    d = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    rows = read((d or P) / "results.json")
    counts = score(rows, d, Path(sys.argv[2]) if d else None)
    if d:
        record(P / "results.json", rows, "--record" not in sys.argv)
    print(counts)
