"""Offline reconstruction of the recorded synthetic study, including raw NuSMV answers."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from reference155 import REFERENCE, V, check, record, sha
from replay155 import OBJECTS, witness
from review import review


def metrics(pairs):
    counts = Counter()
    for actual, prediction in pairs:
        check(actual in ("0", "1", "?") and prediction in ("0", "1", "?"), "label")
        if actual == "?":
            counts["unlabelled"] += 1
        elif prediction == "?":
            counts["unknown"] += 1
        else:
            counts[
                ("T" if actual == prediction else "F")
                + ("P" if prediction == "1" else "N")
            ] += 1
    tp = counts["TP"]

    def fraction(n):
        return tp / n if n else None

    return {
        "n": sum(counts.values()),
        **{k: counts[k] for k in ("TP", "TN", "FP", "FN", "unknown", "unlabelled")},
        "precision": fraction(tp + counts["FP"]),
        "recall": fraction(tp + counts["FN"]),
    }


def decode(log):
    body, marker, _ = log.partition("--- safety-only commands ---")
    check(
        marker
        and not re.search(
            r"\b(?:error|aborting|fatal|undefined)\b", body, re.IGNORECASE
        ),
        "invalid log",
    )
    tokens = []
    for line in body.splitlines():
        s = line.strip().removeprefix("NuSMV > ").strip()
        if s.startswith(("TBV_WINDOW_", "-- invariant ")):
            tokens.append(" ".join(s.split()))
    check(len(tokens) == 11 and tokens[-1] == "TBV_WINDOW_DONE", "window count")
    result = ""
    for i, (stage, symbol) in enumerate(
        zip(
            ("INITIAL", "CONTEXT", "SAVED", "TARGET", "WRITE"),
            ["tbv_initial_probe", *OBJECTS],
            strict=True,
        )
    ):
        check(tokens[2 * i] == "TBV_WINDOW_" + stage, "order")
        answer = tokens[2 * i + 1]
        check(
            answer
            in (
                "-- invariant !" + symbol + " is true",
                "-- invariant !" + symbol + " is false",
            ),
            "expression",
        )
        result += "1" if answer.endswith("false") else "0"
    check(result.startswith("1") and "01" not in result, "initial state or stages")
    return result[1:]


def score(d):
    trial = d / "confirmed"
    run = json.loads((trial / "run.json").read_text())
    check(
        sha((d / "xeon.json").read_bytes()) == REFERENCE == run["reference"],
        "reference",
    )
    labels = json.loads((d / "xeon.json").read_text())
    lines = (trial / "rows.jsonl").read_bytes()
    check(sha(lines) == run["rows"], "ledger")
    raw = [json.loads(line) for line in lines.splitlines()]
    rows = dict(raw)
    check(len(rows) == len(raw) == 4960 and rows.keys() == labels.keys(), "keys")
    groups = defaultdict(list)
    stats = Counter()
    answers = Counter()
    times = []
    for k, r in rows.items():
        t = trial / k
        source = labels[k]
        check("bdd" in r and "?" not in r["bdd"], "incomplete; review before accepting")
        check(
            {p.name: sha(p.read_bytes()) for p in t.iterdir()} == r["evidence"],
            "hashes",
        )
        check(
            [r["evidence"][p] for p in ("source.yml", "reader.yml", "settings.json")]
            == source["hashes"],
            "inputs",
        )
        check(r["model"] == r["evidence"]["pair.smv"], "model")
        expect = source["expected"]
        actual = decode((t / "fast.log").read_text())
        j = json.loads((t / "fast.json").read_text())
        check(
            j["exit_code"] == 0
            and j["status"] == "completed-safety-only"
            and j["initial_states_nonempty"] is True,
            "BDD",
        )
        check(
            actual
            == r["bdd"]
            == "".join(
                {"reachable": "1", "unreachable": "0"}[j["pr_stages"][p]]
                for p in OBJECTS
            ),
            "BDD values",
        )
        times.append(j["seconds"])
        answers[actual] += 1
        for label in ["total", source["media"], source["generator"]]:
            groups[label].append((expect, actual))
        check(("ctl" in r) == (source["ctl"] or expect != actual), "CTL selection")
        if "ctl" in r:
            v = json.loads((t / "ctl.json").read_text())
            check(
                v["exit_code"] == 0
                and v["ctl_initial_states_nonempty"] is True
                and v["initial_states_nonempty"] is True
                and "No deadlock state exists" in (t / "ctl.log").read_text(),
                "CTL domain",
            )
            for index, name in enumerate(OBJECTS):
                [value] = [
                    p["value"]
                    for p in v["properties"]
                    if p["expression"] == "AG !" + name
                ]
                check(value is (actual[index] == "0"), "CTL mismatch")
            check(r["ctl"] == actual, "CTL record")
            stats["checked"] += 1
        if actual[2] == "1":
            check(
                witness(t, json.loads((t / "pair.smv.map.json").read_bytes()))
                == r["witness"],
                "trace",
            )
            stats["witnesses"] += 1
    tables = {
        label: {
            n: metrics((a[i], b[i]) for a, b in group) for i, n in enumerate(OBJECTS)
        }
        for label, group in groups.items()
    }
    small = json.loads((d / "acceptance/results.json").read_text())
    check(all(small[n] == run[n] for n in ["solver", "binary"]), "same build")
    check(
        small["translation_only"]
        == json.loads((V / "v154/results.json").read_text())["translation_only"],
        "assembly",
    )
    samples = Counter()
    for suite in small["synthetic"].values():
        for x in suite.values():
            for mode in ["object", "member"]:
                info = x[mode]
                if info == "no-named-member":
                    samples["unexpressed"] += 1
                else:
                    check(
                        info["expected"] == info["ctl"] == info["staged"]
                        and info["agrees"],
                        "control",
                    )
                    samples[mode] += 1
    check(samples == {"member": 15, "object": 20, "unexpressed": 5}, "control coverage")
    packet = d / "ballots"
    blank = review(packet, packet / "blank-A.csv", packet / "blank-B.csv")
    check(len(blank) == 23 and set(blank.values()) == {"pending"}, "incomplete labels")
    times.sort()
    return {
        "reference": REFERENCE,
        "binary": run["binary"],
        "solver": run["solver"],
        "counts": answers,
        "matrices": tables,
        "ctl": stats,
        "small": samples,
        "structure": small["translation_only"],
        "cohort": json.loads((d / "ballots/packet.json").read_text()),
        "solver_seconds": {
            "median": (times[2479] + times[2480]) / 2,
            "p95": times[4711],
            "max": times[-1],
        },
    }


if __name__ == "__main__":
    data = score(Path(sys.argv[1]))
    print(
        data["counts"], data["ctl"], data["solver_seconds"], data["matrices"]["total"]
    )
    if len(sys.argv) == 3:
        record(Path(sys.argv[2]), data)
    else:
        check(
            data == json.loads((Path(__file__).parent / "results.json").read_text()),
            "published",
        )
