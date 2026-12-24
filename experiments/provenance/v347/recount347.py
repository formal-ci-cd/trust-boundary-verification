"""Reconstruct the frozen restricted inputs and check outcomes by complete permutations."""

import json
import re
from collections import Counter, defaultdict
from itertools import permutations

from reference347 import digest, encode, inputs, need, registry

PIN = "04da2d7db8fe666c20b67a972a32e89dbb204231356154b10d6a2ec9dd3e4020"


def extract(files):
    # A format check for this generator only. No generic YAML parsing or execution.
    src = files["source.yml"].decode()
    read = files["reader.yml"].decode()
    cfg = json.loads(files["settings.json"])
    need(
        cfg["disable_cancel_input"]
        and cfg["operation_outcome"]
        and cfg["require_artifact_selection"]
        and not cfg["send_write_tokens"]
        and cfg["runs"][0]["fork"],
        "fixed assumptions",
    )
    head, body = src.split("      - parallel:\n")
    need(
        "permissions: {contents: read}" in head and head.count("- run:") == 1, "sender"
    )
    children = re.findall(
        r"continue-on-error: (true|false)\n +with:\n +name: (\w+)\n +path: note(\d)\.txt\n",
        body,
    )
    need(
        2 <= len(children) == body.count("uses: actions/upload-artifact@v4") <= 4,
        "children",
    )
    for i, (_, _, number) in enumerate(children):
        need(
            int(number) == i and f"echo note{i} > note{i}.txt\n" in head,
            "one file per child",
        )
    readers = re.findall(
        r"conclusion == '(success|failure)'\n +permissions: \{actions: read, contents: (read|write)\}",
        read,
    )
    need(
        len(readers) == 2
        and len(dict(readers)) == 2
        and read.count("name: report\n") == 2,
        "reader",
    )
    return [(name, t == "true") for t, name, _ in children], dict(readers)


def check_orders(files, answers):
    children, rights = extract(files)
    routes = set()
    per_entry = defaultdict(set)
    per_save = defaultdict(set)
    per_sender = defaultdict(set)
    total = 0
    for seq in permutations(range(len(children))):
        total += 1
        state = ["pending"] * len(children)
        claimed = {}
        entry = None
        snapshots = []
        for i in seq:
            label, soft = children[i]
            if label in claimed:
                state[i] = "tolerated" if soft else "failure"
            else:
                state[i] = "saved"
                claimed[label] = i
                if label == "report":
                    entry = tuple(state)
            if entry:
                snapshots.append(tuple(state))
        finish = "failure" if "failure" in state else "success"
        routes.add((claimed["report"], finish))
        write = rights[finish] == "write"
        per_entry[entry].add(write)
        for snapshot in snapshots:
            per_save[snapshot].add(write)
        per_sender[tuple(state)].add(write)
    need(all(type(v) is bool for v in answers.values()), "nonboolean")
    for i, (label, _) in enumerate(children):
        if label == "report":
            for which in rights:
                need(answers[f"child{i}_{which}"] == ((i, which) in routes), "receipt")
    for which in rights:
        need(answers["to_" + which] == any(v == which for _, v in routes), "generation")
    need(answers["sender_failed"] == answers["to_failure"], "failure")
    need(
        answers["no_pr_artifact_boundary"]
        == any(rights[v] == "write" for _, v in routes),
        "gain",
    )
    need(
        answers["no_pr_object_restored"]
        and answers["no_pr_object_available"]
        and not answers["terminal_without_receipt"]
        and not answers["joint"],
        "events",
    )
    for stage, states, first in [
        ("saved", per_save, per_entry),
        ("sent", per_sender, per_sender),
    ]:
        prefix = "no_boundary_outcome_" + stage
        occupied = set().union(*states.values())
        need(
            answers[prefix]
            and answers[prefix + "_yes"] == (True in occupied)
            and answers[prefix + "_no"] == (False in occupied),
            stage,
        )
        for suffix, groups in [("", states), ("_entry", first)]:
            for label, pattern in [
                ("_only_yes", {True}),
                ("_only_no", {False}),
                ("_branch", {True, False}),
                ("_stuck", set()),
            ]:
                key = prefix + suffix + label
                need(answers[key] == (pattern in groups.values()), key)
        # Idle self-loops are allowed, and every finite prefix extends to a terminal.
        need(
            not answers[prefix + "_may_block"] and answers[prefix + "_may_diverge"],
            stage,
        )
    return total


def audit(rows):
    counts = Counter()
    for key, row in rows.items():
        files = inputs(key)
        need({n: digest(v) for n, v in files.items()} == row["inputs"], "hash")
        a = row["expected"]
        counts["orders"] += check_orders(files, a)
        counts["queries"] += len(a)
        if not a["no_boundary_outcome_saved_yes"]:
            bucket = "negative"
        elif not a["no_boundary_outcome_saved_no"]:
            bucket = "positive"
        elif a["no_boundary_outcome_saved_entry_branch"]:
            bucket = "both_from_one_entry"
        else:
            bucket = "both_need_distinct_entries"
        counts[bucket] += 1
    need(digest(encode(rows)) == PIN, "registry")
    return dict(counts)


if __name__ == "__main__":
    print(audit(registry()))
