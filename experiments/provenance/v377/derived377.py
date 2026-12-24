"""Post-hoc expansion of the frozen predictions into the 33 aggregate observables."""

import json
from collections import Counter
from hashlib import sha256

from compare377 import PIN, expected, need, predictions, record


def expand(mask, missing):
    saved = bool(mask)
    success = bool(mask & 5)
    failure = bool(mask & 6)
    result = {
        "no_pr_artifact_boundary": failure,
        "no_pr_object_available": saved,
        "no_pr_object_restored": saved,
        "to_success": success,
        "to_failure": failure,
        "joint": False,
        "terminal_without_receipt": bool(missing),
    }
    for phase in ("saved", "sent"):
        first = phase == "saved"
        branch = first and bool(mask & 4)
        flags = {
            "": saved,
            "_yes": failure,
            "_no": success,
            "_branch": branch,
            "_stuck": False,
            "_only_yes": failure,
            "_only_no": success,
            "_entry_only_yes": bool(mask & 2) if first else failure,
            "_entry_only_no": bool(mask & 1) if first else success,
            "_entry_branch": branch,
            "_entry_stuck": False,
            "_may_block": False,
            "_may_diverge": saved,
        }
        result.update({"no_boundary_outcome_" + phase + k: v for k, v in flags.items()})
    return result


def evaluate():
    pin = sha256()
    total = 0
    missing = {}
    diff = Counter()
    for key, v in predictions():
        pin.update(record(key, v))
        got = expand(v[0], v[2])
        ref = expected(key)
        jobs = {
            f"j{i}_{kind}" for i in range(5) for kind in ("done", "failed", "skipped")
        }
        need(len(got) == 33 and got.keys() == ref.keys() - jobs, key)
        for k, b in got.items():
            if ref[k] is not b:
                diff[k] += 1
                missing.setdefault(k, key)
        total += 1
    need(total == 53760 and pin.hexdigest() == PIN, "design")
    return {
        "rows": total,
        "per_row": 33,
        "comparisons": 33 * total,
        "differences": sum(diff.values()),
        "differences_by_question": dict(diff),
        "first_by_question": missing,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), sort_keys=True, indent=2))
