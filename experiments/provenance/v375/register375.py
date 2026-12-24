"""Freeze all guarded YAML inputs and 48 boolean predictions before solver calls."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / k) for k in ("v364", "v376")]
import check364 as previous
import orders364 as orders
from orders364 import LABELS, need, template
from reference376 import expected

MODES = ("AAAAA", "AAAAD", "AAAAF", "DDDDA", "DDDDD", "DDDDF")
CONDITION = {"A": "always()", "D": "", "F": "failure()"}


def keys():
    pilot, reg = previous.get_panel()
    selected = [f"{k}-{m}" for k in sorted(reg) for m in MODES]
    return {s for s in selected if s[:-6] in pilot}, selected, reg


def inputs(k):
    c, t, m = k.split("-")
    y = orders.inputs(int(c, 16), int(t, 16))
    lines = []
    seen = []
    for line in y["source.yml"].decode().splitlines(keepends=True):
        if line.startswith("  ") and not line.startswith("   "):
            seen.append(line.strip()[:-1])
        if line == "    if: always()\n":
            sel = CONDITION[m[len(seen) - 1]]
            if not sel:
                continue
            line = f"    if: {sel}\n"
        lines.append(line)
    need(seen == list(LABELS), k)
    y["source.yml"] = "".join(lines).encode()
    y["reader.yml"] = template.inputs((0, 0, 0, 0, 0, 1))["reader.yml"]
    return y


def features(row):
    failed = any(row[f"j{i}_failed"] for i in range(5))
    restored = row["no_pr_object_restored"]
    boundary = row["no_pr_artifact_boundary"]
    need(not boundary or failed and restored, "necessity")
    need(
        boundary == row["to_failure"]
        and restored == (row["to_success"] or row["to_failure"]),
        "receipt",
    )
    absent = row["terminal_without_receipt"]
    need(
        absent == row["j4_skipped"]
        and restored == row["j4_done"]
        and not row["j4_failed"],
        "publish",
    )
    return {
        "settings": 1,
        "possible_failure": failed,
        "publish": restored,
        "no_publish_path": absent,
        "sometimes": restored and absent,
        "branch": row["no_boundary_outcome_saved_entry_branch"],
        "boundary": boundary,
        "independent_candidate": failed and restored,
        "independent_extra": failed and restored and not boundary,
    }


def identify(key):
    return {n: template.digest(b) for n, b in inputs(key).items()}


def registration():
    pilot, selected, reg = keys()
    label_set = sorted(expected(selected[0]))
    need(len(label_set) == 48, "questions")
    digest = sha256()
    totals = defaultdict(Counter)
    hashes = set()
    known = {}
    for k in selected:
        p = k[:-6]
        mode = k[-5:]
        row = expected(k)
        need(
            sorted(row) == label_set and all(type(v) is bool for v in row.values()),
            "labels",
        )
        codes = identify(k)
        data = tuple(codes[n] for n in sorted(codes))
        need(data not in hashes, k)
        hashes.add(data)
        digest.update(template.encode([k, codes, row]))
        if mode == "AAAAA":
            score = reg[p]["type"]
            value = sum(
                weight
                for outcome, weight in (("only_yes", 2), ("only_no", 1), ("branch", 4))
                if row["no_boundary_outcome_saved_entry_" + outcome]
            )
            need(
                value == score and row["no_pr_artifact_boundary"] == bool(score & 6), k
            )
        known[k] = (
            "".join(str(int(row[n])) for n in label_set),
            template.digest(template.encode(codes)),
        )
        totals[mode].update({n: int(v) for n, v in features(row).items()})
    need(len(pilot) == 102 and len(selected) == 53760, "panel")
    return {
        "digest": digest.hexdigest(),
        "size": len(selected),
        "questions": len(selected) * 48,
        "labels": label_set,
        "pilot": sorted(pilot),
        "counts": totals,
    }, known


if __name__ == "__main__":
    print(json.dumps(registration()[0], sort_keys=True, indent=2))
