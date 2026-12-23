"""Bind decomposed question results to the original eight ordered expressions."""

import sys
from collections import Counter
from pathlib import Path

from byquestion import V, larger, probe, read, record, require, sha, trial

sys.path.insert(0, str(V / "v194"))
from factor import parse_results
from receipt import single, verify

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
    sig = read((previous if previous else V / "v219") / "results.json")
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
                if previous and d:
                    p = previous / k
                    text = (p / "original.smv").read_text()
                    require(
                        sha(text.encode()) == original
                        and sha(single(text)[0].encode()) == sig[k]["single"]
                        and verify(prev[k], p, "coi", True, None) == trial,
                        "P2 replay",
                    )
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


def compare_prior(prior, rows, old_p2, current_p2):
    require(prior.keys() == rows.keys(), "population")
    changed = []

    def compare(k, a, b):
        if (a["status"], a["answers"]) != (b["status"], b["answers"]):
            changed.append((k, a["status"], b["status"]))

    for k, row in prior.items():
        for field in ("original", "single", "formula"):
            require(row[field] == rows[k][field], field)
        compare(k, row, rows[k])
    for k in ["31-same", "31-different"]:
        for field in ("original", "single"):
            require(old_p2[k][field] == current_p2[k][field], field)
        compare(k + "-2", old_p2[k]["coi"], current_p2[k]["coi"])
    return changed


if __name__ == "__main__":
    d = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    rows = read((d or P) / "results.json")
    counts = score(rows, d, Path(sys.argv[2]) if d else None)
    if d:
        if "--record" in sys.argv:
            record(P / "results.json", rows, False)
        print(
            "status or answer changes",
            compare_prior(
                read(P / "results.json"),
                rows,
                read(V / "v219/results.json"),
                read(Path(sys.argv[2]) / "results.json"),
            ),
        )
    print(counts)
