"""Recompute exclusive outcome classes from the named answers, not the prediction."""

from collections import Counter
from pathlib import Path

from both322 import ARMS, LABELS, PIN, encode, need, read, registry, score, sha


def stats(record):
    ref = registry()
    need(sha(encode(ref)) == record["pin"] == PIN, "pin")
    counts = score(record["rows"], ref)
    need(
        counts == record["score"] and not counts["unknown"] and not counts["wrong"],
        "score",
    )
    classes = {k: Counter() for k in ARMS}
    observations = {}
    for k, *arms in record["rows"]:
        signatures = []
        for name, (bits, query, log) in zip(ARMS, arms, strict=True):
            need(
                len(bits) == 42
                and len(query) == len(log) == 64
                and set(query + log) <= set("0123456789abcdef"),
                k,
            )
            need(
                observations.setdefault(query, bits) == bits,
                "identical probes disagree",
            )
            v = dict(zip(LABELS, [x == "1" for x in bits], strict=True))
            signatures.append([])
            for phase in ["C", "D"]:

                def answer(suffix, p=phase, results=v):
                    return results["boundary", p, suffix]

                need(
                    answer("")
                    and not answer("_stuck")
                    and not answer("_may_block")
                    and answer("_may_diverge"),
                    k,
                )
                need(
                    v["receipt", phase, "_yes"] and not v["receipt", phase, "_no"],
                    "plain",
                )
                y, n, branch = answer("_yes"), answer("_no"), answer("_branch")
                need(
                    (y or n)
                    and branch == answer("_entry_branch")
                    and (not branch or y and n),
                    k,
                )
                category = (
                    ("both_same" if branch else "both_separate")
                    if y and n
                    else ("required" if y else "absent")
                )
                c = classes[name]
                c[phase + "/" + category] += 1
                c[phase + "/later_only"] += answer("_only_yes") and not answer(
                    "_entry_only_yes"
                )
                c[phase + "/possible"] += y
                signatures[-1].extend([y, n])
        need(signatures[0] == signatures[2], "outcomes changed on preselection")
        need(
            all(not s or f for f, s in zip(*signatures[:2], strict=True)),
            "success restriction",
        )
    return classes


if __name__ == "__main__":
    results = read(Path(__file__).with_name("results.json").read_bytes())
    for name, c in stats(results).items():
        print(name, dict(c))
