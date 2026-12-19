"""Reconcile cross-host solver summaries and the unmodified historical queries."""

import json
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent


def read(p):
    return json.loads((HERE / p).read_bytes())


def check(v, k):
    if not v:
        raise ValueError(k)


def validate():
    earlier = read("../v38/results.json")["records"]
    replay = read("../v43/results.json")
    ml = read("ml.json")
    xe = read("xeon.json")
    check(
        ml["binary"] == xe["binary"]
        and ml["solver"] == xe["solver"] == replay["solver"],
        "worker builds",
    )
    check(
        ml["limit"] == xe["limit"] == 7200 and len(ml["rows"]) == len(xe["rows"]) == 12,
        "size",
    )
    check(len(replay["rows"]) == 16, "old total")
    cases = [1, 2, 4, 8, 16, 32]
    for n in cases:
        for mode in ("original", "group"):
            k = f"{mode}-{n}"
            old = mode == "original"
            row = ml["rows"][k]
            target = xe["rows"][k]
            check(
                all(row[f] == target[f] for f in ("bytes", "dependencies", "sha")),
                "input " + k,
            )
            check(row["dependencies"] == (n + 3) * (n + 3 if old else 5), "bits " + k)
            for solver in ("sat", "backward"):
                a, b = row[solver], target[solver]
                check(
                    a["commands"] == b["commands"]
                    and a["model"] == b["model"] == row["sat"]["model"],
                    "window " + k,
                )
                if old:
                    check(
                        a["model"]
                        == earlier[f"first/per-edge-{n}/free/{solver}"]["model"],
                        "unmodified",
                    )
                for r in (a, b):
                    check(
                        set(r["answers"]) == {"initial", "both", "single"}, "questions"
                    )
                    expected = "reach" if r["status"] == "match" else "unknown"
                    check(set(r["answers"].values()) == {expected}, "answer")
                    if expected == "unknown":
                        check(
                            solver == "backward"
                            and r["status"] == "timeout"
                            and r["elapsed_ms"] >= 7199990,
                            "timeout",
                        )
        if n in (8, 16, 32):
            for direction in ("backward", "forward", "forward-backward", "sat"):
                r = replay["rows"][f"{n}/{direction}"]
                check(
                    r["model"] == xe["rows"][f"original-{n}"]["sat"]["model"],
                    "pinned question",
                )
                if direction == "sat":
                    check(r["status"] == "match", "control")
                else:
                    check(
                        r["timeout"]
                        and r["stage"] == "both"
                        and r["limit_seconds"] == 16200
                        and set(r["answers"].values()) == {"unknown"},
                        "timeout window",
                    )
    for host in (ml, xe):
        for mode in ("original", "group"):
            rows = [
                r["backward"]
                for k, r in host["rows"].items()
                if k.startswith(mode + "-")
            ]
            print(mode, Counter(r["status"] for r in rows))
    for n in cases:
        print(
            n,
            *[
                round(r["elapsed_ms"] / 1000, 3)
                if r["status"] == "match"
                else "unknown"
                for host in (xe, ml)
                for mode in ("original", "group")
                for r in [host["rows"][f"{mode}-{n}"]["backward"]]
            ],
        )


if __name__ == "__main__":
    validate()
