"""Recount the two archives, then link each diagram to its original v341 trial."""

import gzip
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v357"), str(V / "v360")]
from add359 import verify
from audit360 import records
from recount357 import check_rows, count_all, need, read
from run357 import P

FIELDS = (
    "initial",
    "reachable",
    "initial_bitstrings",
    "reachable_bitstrings",
    "domain",
    "bits",
    "nodes",
    "projection",
)


def compare_diagrams(folder):
    raw = (V / folder / "graphs.json.gz").read_bytes()
    other = records(raw)["rows"]
    graphs = read(gzip.decompress(raw))
    if folder == "v357":
        summary = read((V / folder / "summary.json").read_bytes())
        count_all(summary, graphs)
        rows = {k: r for group in summary.values() for k, r in group["rows"].items()}
    else:
        summary = read((V / folder / "results.json").read_bytes())
        verify(summary)
        rows = summary["rows"]
        check_rows(rows, graphs)
    need(rows.keys() == other.keys(), "same diagrams")
    for k, obs in rows.items():
        a = other[k]
        need(all(obs[x] == a[x] for x in FIELDS), (k, "second algorithm"))
        if k != "toy":
            need(
                a["free_fields"]
                == {
                    "activity_r0": 3,
                    "repository_default_write": 2,
                    "event_literals": 5,
                    "conclusion_literals": 2,
                },
                (k, "free fields"),
            )
    return {k: r for k, r in rows.items() if k != "toy"}


def match(key, obs, trial, note):
    need(obs["model"] == trial["probe"] == note["probe"], (key, "model"))
    need(obs["order"] == trial["order"] == note["order"], (key, "order"))
    need(obs["bits"] == note["bits"]["state"] + note["bits"]["frozen"], "bits")
    need(not trial["timeout"] and trial["exit"] == 0, "execution")
    need(obs["initial"] == "180" and trial["log"] == note["log"], "trial")
    if "unknown" in trial:
        need(
            trial["unknown"] == "response"
            and "states" not in trial
            and note["readout"] == "inf (2^inf) out of inf (2^inf)"
            and obs["display"] == "inf"
            and obs["diameter"] == note["diameter"],
            (key, "nonfinite"),
        )
        return "inf"
    need(
        obs["display"] == trial["states"] and obs["diameter"] == trial["diameter"],
        (key, "display"),
    )
    if trial["states"].isdigit():
        need(obs["reachable"] == trial["states"], "integer display")
        return "integer"
    return "rounded"


def check():
    first = compare_diagrams("v357")
    second = compare_diagrams("v359")
    need(
        len(first) == 36 and len(second) == 10 and not first.keys() & second.keys(),
        "split",
    )
    diagrams = first | second
    base = V / "v341"
    reference = read((base / "forecast.json").read_bytes())
    evidence = read((base / "evidence.json").read_bytes())
    need(diagrams.keys() == evidence.keys() == reference["rows"].keys(), "coverage")
    totals = Counter()
    for group in ("small", "large"):
        old = read((base / f"{group}.json").read_bytes())
        need(old["pin"] == P and old["solver"] == reference["solver"], "reference")
        need(
            old["rows"].keys()
            == {k for k, r in reference["rows"].items() if r["pool"] == group},
            "panel",
        )
        for k, trial in old["rows"].items():
            obs = diagrams[k]
            kind = match(k, obs, trial, evidence[k])
            totals[kind] += 1
            need(reference["rows"][k]["states"] == obs["reachable"], (k, "prediction"))
            if k in second or kind == "inf":
                print(k, kind, obs["reachable"])
    need(totals == {"integer": 34, "rounded": 8, "inf": 4}, "displays")
    print("counts, model and order agree", len(diagrams), dict(totals))
    print("internal nodes", sum(r["nodes"] for r in diagrams.values()))


if __name__ == "__main__":
    check()
