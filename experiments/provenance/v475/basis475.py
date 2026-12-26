"""Select 20 named queries; restore 32 NuSMV Boolean values, never traces."""

import re
from collections.abc import Mapping

PHASES = ("saved", "sent")
# Indexed by the set of possible endings: gain=1, plain=2, missing=4.
EXACT = (
    "stuck", "exact_gain", "exact_plain", "exact_gain_plain",
    "exact_missing", "exact_gain_missing", "exact_plain_missing", "three",
)
SUBSETS = ("gain", "plain", "both_received", "missing", "gain_missing", "plain_missing")


def names(obj: str) -> list[str]:
    if not isinstance(obj, str) or not re.fullmatch(r"object_(0|[1-9][0-9]*)", obj):
        raise ValueError("expected a canonical object ID such as object_0")
    selected = []
    for phase in PHASES:
        base = f"no_delivery_{obj}_{phase}"
        selected.extend((base, base + "_same_initial"))
        selected.extend(base + "_entry_" + EXACT[m] for m in (0, 7, 1, 2, 3, 4, 5, 6))
    return selected


def expand(obj: str, answers: Mapping[str, bool]) -> dict[str, bool]:
    selected = names(obj)
    if not isinstance(answers, Mapping) or set(answers) != set(selected):
        raise ValueError(f"expected exactly the 20 selected names for {obj}")
    if any(type(answers[n]) is not bool for n in selected):
        raise ValueError("every selected result must be a NuSMV Boolean")
    result = {n: answers[n] for n in selected}
    for phase in PHASES:
        prefix = f"no_delivery_{obj}_{phase}_entry_"
        prohibited = [answers[prefix + label] for label in EXACT]
        for wanted, label in enumerate(SUBSETS, 1):
            # The prohibition holds iff every superset is prohibited.
            result[prefix + label] = all(
                prohibited[m] for m in range(1, 8) if m & wanted == wanted
            )
    return result
