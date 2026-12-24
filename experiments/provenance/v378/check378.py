"""Reconcile the public aggregates. No corpus or private identifiers are needed."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(ok):
    if not ok:
        raise ValueError("aggregate mismatch")


def main():
    early = json.loads((ROOT / "v303/summary.json").read_bytes())
    recent = json.loads((ROOT / "v374/totals.json").read_bytes())
    data = json.loads((ROOT / "v378/summary.json").read_bytes())
    check(early["missing"] == recent["missing"])
    grades = data["grades"]
    counts = data["counts"]
    all_sites = early["artifact_positions"]
    check(
        early["artifact_positions"]
        == {
            "mapped": grades["mapped"],
            "rejected": grades["rejected"],
            "missing": sum(grades.values()) - grades["mapped"] - grades["rejected"],
        }
    )
    check(
        {
            k + "-" + k: v
            for k, v in {
                "all": all_sites["mapped"],
                "rejected": all_sites["rejected"],
                "missing": all_sites["missing"],
            }.items()
        }
        == recent["details"]["sites-artifact"]
    )
    check(sum(grades.values()) == 825 and sum(data["roots"].values()) == 272)
    check(
        all(
            recent["details"]["after-artifact"][k] == v
            for k, v in data["roots"].items()
        )
    )
    for row in counts.values():
        check(
            0 < row["roots"] <= row["sites"]
            and 0 < row["documents"] <= row["unique_sites"] <= row["sites"]
            and 0 <= row["upload"] <= row["sites"]
        )
    for prefix, n in (
        ("trial", 31),
        ("catalog", 31),
        ("source", 31),
        ("route", 31),
        ("retried", 23),
        ("unsupplied", 10),
        ("argument", 9),
    ):
        check(
            sum(v["sites"] for k, v in counts.items() if k.startswith(prefix + "/"))
            == n
        )
    check(
        counts["trial/no trial/absent"]["sites"]
        == early["missing"]["no_step_alternative"]["not_supplied"]
    )
    check(
        counts["unmapped/composite"]["upload"]
        == early["missing"]["reasons"]["action/Upload/no_step"]
    )
    check(
        counts["unmapped/composite"]["roots"]
        == early["missing"]["inputs_per_reason"]["no_step"]
    )
    wanted = {
        "composite",
        "empty candidates",
        "quoted",
        "shell notation",
        "reserved environment",
        "unresolved name",
    }
    partition = data["missing_per_root"]
    check(sum(partition.values()) == 36)
    for k in grades.keys() - {"mapped", "rejected"}:
        check(
            sum(v for group, v in partition.items() if k in group.split("+"))
            == counts["unmapped/" + k]["roots"]
        )
    selected = sum(
        v for group, v in partition.items() if wanted & set(group.split("+"))
    )
    potential = sum(
        v for group, v in partition.items() if set(group.split("+")) <= wanted
    )
    check(selected == counts["selected/all"]["roots"] and potential == 23)
    check(sum(grades[k] for k in wanted) == counts["selected/all"]["sites"] == 40)
    print("sites", 40, "roots", selected, "upper bound", potential)


if __name__ == "__main__":
    main()
