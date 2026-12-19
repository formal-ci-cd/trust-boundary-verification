"""Check public evidence only. No workflow, external corpus, or solver is needed."""

import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parent


def read(p):
    return json.loads((V / p).read_bytes())


def digest(p):
    return hashlib.sha256((V / p).read_bytes()).hexdigest()


def check(value, label):
    if not value:
        raise ValueError(label)


def coverage():
    source = read("v51/compare.json")
    study = read("v61/matrix.json")
    labels = [f"{i:03b}" for i in range(8)]
    check(study["layout"] == labels and sum(study["cells"].values()) == 93, "grid")
    check(
        source["totals"]["n"] == 1000
        and source["totals"]["compiled"] == 936
        and source["records_sha"] == study["records"]["000"],
        "cohort",
    )
    check(
        source["all"]["grades"] == dict(all=802, none=118, partial=4, rejected=104),
        "positions",
    )
    check(
        sum(source["all"]["grades"].values()) == 1028
        and source["all"]["files"] == 316
        and source["by_input"]["complete"] == 230,
        "units",
    )
    for i, k in enumerate(labels):
        item = study["counts"][k]
        check(
            item["flat"] == 936
            and item["receivers"] == 93
            and item["objects_at_receipts"] == 11872,
            "unchanged",
        )
        check(
            item["named"]
            == sum(n for code, n in study["cells"].items() if code[i] == "1")
            and item["complete_named"] <= item["named"],
            "named",
        )
    for i, k in enumerate(labels[:4]):
        x, y = [study["counts"][z] for z in (k, labels[i + 4])]
        delta = study["match_deltas"][k]
        check(
            x["sites"] + delta["added_sites"] - delta["lost_sites"] == y["sites"],
            "positions delta",
        )
        for mask, field in [("01", "added_inputs"), ("10", "lost_inputs")]:
            check(
                sum(n for s, n in study["cells"].items() if s[i] + s[i + 4] == mask)
                == delta[field],
                "input delta",
            )
    check(
        [study["counts"][k]["named"] for k in labels] == [7, 33, 33, 57, 5, 33, 31, 57],
        "names",
    )
    check(study["counts"]["111"]["complete_named"] == 47, "conditional completeness")
    print("Offline sample: 936/1000 flattened, 93 receipt candidates, 5/7 to 57 named")


def grids():
    ref = read("v67/controls.json")
    for p in ("v57/xeon-ctl.json", "v57/ml-ctl.json", "v61/ctl.json", "v67/ctl.json"):
        rows = read(p)
        check(rows["answer_digest"] == ref["answers"] and not rows["inconsistent"], p)
        check(
            rows["total_confirmed"]
            == rows["initial_confirmed"]
            == rows["distinct"]
            == 4352
            and rows["inputs"] == 6144,
            p,
        )
        check(
            sum(v["answered"] for v in rows["groups"].values()) == 155392
            and all(v["planned"] == v["answered"] for v in rows["groups"].values()),
            p,
        )
        check(sum(v["counts"]["reach"] for v in rows["groups"].values()) == 52, p)
        check(rows["distribution"] == {"completed-with-unknown-coverage": 4352}, p)
    cases = read("v57/summary49.json")
    check(cases["count"] == 4096 and len(cases["variants"]) == 4, "reference scope")
    for variant, pair in cases["variants"].items():
        check(
            pair["sat"] == pair["backward"] and not pair["sat"]["mismatches"], variant
        )
        terms = pair["sat"]["by_term"]
        check(
            len(terms) == 12 and all(sum(c.values()) == 1024 for c in terms.values()),
            variant,
        )
    latest = read("v61/grid56.json")
    check(
        latest["trials"] == 2048
        and not latest["mismatch"]
        and len(latest["by_term"]) == 8,
        "Cache grid",
    )
    for m, r in latest["by_term"].items():
        check(len(r) == 16 and all(sum(c.values()) == 512 for c in r.values()), m)
        check(r == latest["by_term"][m.replace("/sat", "/backward")], m)
    check(
        ref["stats"] == dict(models=4352, properties=155392, witnesses=52)
        and ref["outcomes"] == dict(done=26, failed=26),
        "witnesses",
    )
    check(
        sum(r["queries"] for r in ref["legacy"].values()) == 690
        and all(
            r["changed"] == 0 and r["planned"] == r["answered"] == r["same_model"]
            for r in ref["legacy"].values()
        ),
        "legacy",
    )
    print(
        "Synthetic: 4352 different models, 155392 CTL checks, 52 L2 traces, 690 historical checks"
    )


def solvers():
    with tempfile.TemporaryDirectory() as d:
        for script, expected in [
            ("v50/rollup.py", "v50/summary.json"),
            ("v60/score.py", "v60/score.json"),
        ]:
            target = Path(d) / Path(script).stem
            subprocess.run(
                [sys.executable, "-B", V / script, target],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            check(json.loads(target.read_bytes()) == read(expected), script)
    check(
        read("v60/score.json")["combined"]
        == {"checked/reachable": 26, "checked/unreachable": 26},
        "matched controls",
    )
    matrix = read("v64/summary.json")
    pairs = Counter()
    times = [[], []]
    for name in read("v60/xeon-first.json")["records"]:
        for rep in (0, 1):
            cells = [
                matrix["records"][f"{name}/{rep}/{k}"] for k in ("original", "coi")
            ]
            x, y = cells
            check(x["model"] == y["model"] and x["order"] != y["order"], "pair")
            pairs[x["result"] + "/" + y["result"]] += 1
            if all(r["result"] in ("reachable", "unreachable") for r in cells):
                for t, r in zip(times, cells, strict=True):
                    t.append(r["elapsed_ms"] / 1000)
    check(
        pairs == matrix["pairs"] and not matrix["mismatches"] and len(times[0]) == 96,
        "COI timing",
    )
    print("Matched BDD medians (seconds)", [round(median(t), 3) for t in times])
    rows = read("v66/initial.json")["rows"]
    check(
        len(rows) == 256 and all(v["original"] == v["expected"] for v in rows.values()),
        "finite",
    )
    check(sum(v["coi"] != v["expected"] for v in rows.values()) == 138, "projection")
    before, after = [read("v66/" + n + ".json") for n in ("before", "after")]
    for r in [before, after]:
        check(
            r["sample"] == digest("v66/initial.json")
            and sum(r["matrix"].values()) == r["total"] == 1024,
            "CLI",
        )
    check(len(before["unexpected"]) == 212 and not after["unexpected"], "admission")
    check(
        after["binary"]
        == read("v67/rebuild.json")["binary"]
        == read("v67/controls.json")["binary"],
        "release",
    )
    print(
        "Reachability: 26 positive, 26 negative, 52 prerequisites. Verifier controls: 1024/1024"
    )


def full():
    original = read("v68/summary.json")
    check(
        original["source"] == digest("v60/xeon-first.json")
        and original["binary"] == read("v67/rebuild.json")["binary"],
        "full inputs",
    )
    rows = original["rows"]
    check(
        len(rows) == 52
        and Counter(r["got"] for r in rows.values())
        == dict(reachable=18, unreachable=18, unknown=16),
        "full initial",
    )
    check(not original["mismatches"] and original["ctl"] == 3996, "first full")
    print("Full model checks within 1500 s: 36/52")
    latest = read("v68/extended.json")
    check(
        latest["prior"] == digest("v68/summary.json")
        and latest["limit"] == 4800
        and not latest["mismatches"],
        "retry provenance",
    )
    check(
        set(latest["rows"]) == {k for k, r in rows.items() if r["status"] == "timeout"},
        "retry coverage",
    )
    merged = {**rows, **latest["rows"]}
    ctl = 0
    for k, r in merged.items():
        check(
            r["expected"] == rows[k]["expected"] and r["planned"] == rows[k]["planned"],
            k,
        )
        if r["status"] == "timeout":
            check(r["got"] == "unknown" and r["elapsed_ms"] >= 4799900, "timeout")
        else:
            check(
                r["status"].startswith("completed-")
                and r["got"] == r["expected"]
                and r["exit"] == 0
                and r["observed_totality"]
                and r["observed"] == r["planned"],
                k,
            )
            ctl += r["observed"]
    check(
        Counter(r["got"] for r in merged.values()) == latest["answers"]
        and Counter(r["status"] for r in merged.values()) == latest["combined"]
        and ctl == latest["ctl"],
        "retry counts",
    )
    tail = read("v68/stalls.json")
    check(
        tail["summary"] == digest("v68/extended.json")
        and tail["accepted"] == ctl == 6096
        and tail["planned"] == sum(r["planned"] for r in merged.values()) == 12540
        and set(tail["timeouts"])
        == {k for k, v in merged.items() if v["got"] == "unknown"}
        and len(tail["timeouts"]) == 10,
        "incomplete models",
    )
    for key, x in tail["timeouts"].items():
        r = merged[key]
        check(
            x["raw_sha"] == r["solver_log"]
            and x["observed"] == r["observed"]
            and x["totality_marker"] == r["observed_totality"],
            "progress",
        )
    check(
        sum(v["observed"] for v in tail["timeouts"].values()) == tail["partial"] == 413
        and tail["timeouts"]["128-artifact-keep"]["missing_when_partial"]
        == {"AG !l2_target": 1},
        "partial results",
    )
    print("Full model checks after retries", latest["answers"], "CTL answers", ctl)


def clean_build():
    record = read("v69/result.json")
    check(
        record["binary"] == read("v67/controls.json")["binary"]
        and record["records"] == read("v61/matrix.json")["records"],
        "clean build",
    )
    check(
        len(record["matched"]) == 5
        and all(digest(k) == v for k, v in record["matched"].items()),
        "clean build evidence",
    )
    check(
        [sum(r[x] for r in record["suites"]) for x in ("passed", "failed", "ignored")]
        == [680, 0, 2],
        "suites",
    )
    print(
        "Clean archive: 680 tests passed, 2 ignored. Eight settings on the same corpus."
    )


def unrelated_observers():
    result = read("v70/summary.json")
    check(
        result["binary"] == read("v69/result.json")["binary"]
        and not result["unexpected"],
        "regression",
    )
    check(
        len(result["rows"]) == 24
        and sum(len(v["answers"]) for v in result["rows"].values())
        == result["queries"]
        == 96,
        "observer volume",
    )
    counts = Counter()
    for key, row in result["rows"].items():
        suffix, condition, mode = key.split("/")
        expected = suffix == "none" or mode == "filtered"
        check(row["member"] == row["expected_member"] == expected, key)
        if expected:
            check(
                row["answers"]["l2"]
                == ("reach" if condition == "basic" else "unreachable")
                and row["answers"]["without_kind"] == "unreachable",
                key,
            )
        else:
            check("l2" not in row["answers"], key)
        check(
            row["answers"]["whole"]
            == ("unreachable" if condition == "skip" else "reach"),
            key,
        )
        counts[mode + "/" + row["answers"].get("l2", "unexpressed")] += 1
    check(counts == result["counts"], "observer counts")
    print("Observer controls: 24 conditions, 96 checks")


if __name__ == "__main__":
    coverage()
    grids()
    solvers()
    clean_build()
    full()
    unrelated_observers()
