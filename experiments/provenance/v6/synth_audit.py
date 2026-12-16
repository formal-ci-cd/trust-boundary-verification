"""Cross-check exact inputs, query/answer pairing, premise and foil. Fail closed."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from policy import blocked
from records import distribution
from study import PIN, check, decode, read, request, sha
from swapped_trace import main as swap_check


def indexed(d):
    rows = [json.loads(x) for x in (d / "reports.jsonl").read_text().splitlines()]
    entries = {r["key"]: r for r in rows}
    check(len(entries) == len(rows), "duplicate key")
    return entries


def check_log(d, version, r):
    f = d / (version + ".log")
    cmd = d / (version + ".in")
    keys = re.findall(r"^  test_(\w+) := ", (d / "test.smv").read_text(), re.MULTILINE)
    if d.parent.name == "sides":
        check(
            len(keys) == 13
            and keys[-4:] == ["lineage_split", "rights_split", "lineage_bypass", "unused"],
            "supplement",
        )
        keys = keys[-4:]
    check(
        len(set(keys)) == len(keys) > 0
        and sha(f) == r["log"]
        and sha(cmd) == r["commands"]
        and cmd.read_bytes() == request(version, keys),
        "request",
    )
    check(not r["timeout"] and r["exit"] == 0, "unfinished")
    obs = decode(f.read_bytes(), keys)
    check(obs == r["answers"], "answer drift")
    return obs


def assess(d):
    design = d / "relay/design.json"
    check(sha(design) == PIN, "design")
    cases = read(design)
    first = indexed(d / "first")
    pins = read(d / "first/pins.json")
    check(pins["reports"] == sha(d / "first/reports.jsonl") and pins["design"] == PIN, "reports")
    side = indexed(d / "sides")
    policy = indexed(d / "policy")
    check(cases.keys() == first.keys() == side.keys() and len(first) == 288, "key coverage")
    check(policy.keys() == {k for k in cases if blocked(k) is not None}, "subset")
    result = Counter()
    checks = Counter()
    words = defaultdict(Counter)
    cost = defaultdict(list)
    for key, meta in cases.items():
        wd = d / "first" / key
        word, cut, op, _scope = key.split("-")
        row = first[key]
        check(row == read(wd / "result.json") and sha(wd / "test.smv") == row["model"], "index")
        extra = d / "sides" / key
        check(
            sha(extra / "test.smv") == side[key]["model"] and side[key]["original"] == row["model"],
            "side drift",
        )
        unchanged = re.sub(
            r"^  test_(?:rights_split|lineage_split|lineage_bypass|unused) := .*;\n",
            "",
            (extra / "test.smv").read_text(),
            flags=re.MULTILINE,
        )
        check(unchanged == (wd / "test.smv").read_text(), "side model")
        for v in "ab":
            w = wd / v
            check(all((w / name).read_text() == s for name, s in meta[v].items()), "YAML")
            check(
                sha(w / "model.smv") == row[v]["model"]
                and sha(w / "model.smv.map.json") == row[v]["mapping"]
                and sha(w / "compile.log") == row[v]["log"]
                and row[v]["exit"] == 0,
                "translation",
            )
        answer = check_log(wd, "bdd", row["bdd"])
        check(answer == check_log(wd, "sat", row["sat"]), "different solvers")
        for method in ("sat", "bdd"):
            for metric in ("elapsed_ms", "rss_bytes"):
                cost[(method, len(word), metric)].append(row[method][metric])
        other = check_log(extra, "bdd", side[key])
        checks.update({q: int(v) for q, v in other.items()})
        correct = (
            "match"
            if answer == meta["expect"]
            else "vacuous"
            if not answer["complete"]
            else "mismatch"
        )
        check(correct == row["status"], "changed status")
        result[correct] += 1
        words[word][correct] += 1
        words[word]["cross" if int(cut) else "single"] += 1
        for q, yes in answer.items():
            result[q] += int(yes)
        if key in policy:
            check(correct == "vacuous" and not any(answer.values()), "original premise not blocked")
            more = policy[key]
            check(
                more["idx"] == blocked(key) and len(more["answers"]) == 4, "policy comparison count"
            )
            for v in "ab":
                for tag in ["historical", "current"]:
                    label = v + "-" + tag
                    extra_row = more["answers"][label]
                    pd = d / "policy" / key / label
                    check(
                        all(
                            (pd / n).read_text() == s and sha(pd / n) == extra_row["input"][n]
                            for n, s in meta[v].items()
                        ),
                        "policy input",
                    )
                    check(
                        sha(pd / "test.smv") == extra_row["query"]
                        and sha(pd / "model.smv") == extra_row["smv"],
                        "policy model",
                    )
                    if tag == "current":
                        check(extra_row["smv"] == row[v]["model"], "same nominal model")
                    actual = check_log(pd, "bdd", extra_row["solver"])
                    check(
                        actual
                        == {
                            "prefix": True,
                            "created": tag == "historical",
                            "received": tag == "historical",
                            "through": tag == "historical",
                        },
                        "policy facts",
                    )
        else:
            check(correct == "match", "unexplained outcome")
            check(
                answer["same"] != answer["changed"] and answer["linked"] != answer["unlinked"],
                "non-unique",
            )
            check(
                other["unused"] == (op == "constant")
                and not any(other[q] for q in ("lineage_split", "rights_split", "lineage_bypass")),
                "other effects",
            )
    return {
        "design": PIN,
        "pairs": len(first),
        "initial": result,
        "words": words,
        "side_queries": checks,
        "posthoc_prefix_runs": 4 * len(policy),
        "cost": {
            f"{method}-{n}-{metric}": distribution(samples)
            for (method, n, metric), samples in cost.items()
        },
    }


if __name__ == "__main__":
    d = Path(sys.argv[1])
    summary = assess(d)
    swap_check(d / "swap/design.json", d / "swap2")
    print(summary["initial"], summary["side_queries"])
    (d / "synthesis.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
