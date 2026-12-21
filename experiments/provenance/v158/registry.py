"""Inventory feature and maintenance commits too; a source commit is not a bug count."""

import json
import re
import subprocess
import sys
from pathlib import Path

BASE = "22e0f4ad3d3238f19dc4ded1b3b16839e0ecb298"
GROUPS = {
    "matrix": ["d4e3f1e"],
    "permissions": ["46f34fd", "5fb08d7"],
    "steps": ["451257a", "19e27e2", "52a38cf", "e01ae7f", "b9f9ddc", "88201e3"],
    "whitespace": ["1146345", "e0e5b3a", "6d2bddd"],
    "ids": ["410c073", "c3976ea", "ca34d05"],
    "declarations": ["1294fcc"],
    "saturation": ["fa4b4c3"],
    "length": ["8a57478", "f8f10f2", "f4db682"],
}
NAMES = {
    "matrix": "generated_matrix_tuple_identity_survives_axis_order_and_literal_types",
    "permissions": "generated_unknown_producer_receipt_requires_execution_and_correct_job_permission",
    "steps": "step_tokens_and_expression_validity_survive_spelling_changes",
    "whitespace": "generated_boundary_whitespace_is_shared_by_ids_names_paths_and_policy",
    "ids": "generated_id_selector_normalization_and_use_flags",
    "declarations": "generated_id_selector_normalization_and_use_flags",
    "saturation": "generated_saturation_requires_a_prior_visible_save",
    "length": "generated_length_constraints_share_the_same_value_until_a_new_write",
}


def inventory():
    lines = subprocess.check_output(
        ["git", "log", "--no-merges", "--format=%H %s", BASE, "--", "src"], text=True
    ).splitlines()
    rows = []
    tests = "\n".join(f.read_text() for f in Path("tests").rglob("*.rs"))
    for line in lines:
        oid, title = line.split(" ", 1)
        marker = bool(
            re.match(r"fix[:( ]", title, re.IGNORECASE) or re.search("修正|訂正", title)
        )
        tags = [tag for tag, ids in GROUPS.items() if oid[:7] in ids]
        for tag in tags:
            if f"fn {NAMES[tag]}(" not in tests:
                raise ValueError(tag)
        rows.append(
            {
                "commit": oid,
                "fix_marker": marker,
                "partial_tests": [NAMES[tag] for tag in tags],
            }
        )
    if (
        len(rows),
        sum(r["fix_marker"] for r in rows),
        sum(bool(r["partial_tests"]) for r in rows),
    ) != (134, 21, 20):
        raise ValueError("review history manually")
    return {"through": BASE, "rows": rows}


if __name__ == "__main__":
    result = inventory()
    dst = Path(__file__).parent / "history.json"
    if "--freeze" in sys.argv:
        with dst.open("x") as f:
            json.dump(result, f, indent=2)
            f.write("\n")
    elif result != json.loads(dst.read_text()):
        raise ValueError("history")
    print(
        "unmapped with fix marker",
        [
            r["commit"][:7]
            for r in result["rows"]
            if r["fix_marker"] and not r["partial_tests"]
        ],
    )
