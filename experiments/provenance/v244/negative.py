"""Mutate copies of the stored records only. Raw solver replay is separate."""

import sys
from copy import deepcopy
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in (246, 245, 234)]
from projection import interpretation, read, require
from recount245 import recount
from recount246 import check_records


def reject(check, record, change):
    test = deepcopy(record)
    change(test)
    try:
        check(test)
    except (ValueError, KeyError):
        return
    raise AssertionError("a corrupted record was accepted")


def main():
    k = "NC-1-success-1-early"
    later = k.replace("early", "late")
    values = read((V / "v234/results.json").read_bytes())["rows"][k]["values"]
    paths = read((V / "v246/results.json").read_bytes())
    controls = read((V / "v245/results.json").read_bytes())
    require(
        interpretation(values)["branch"]
        and check_records(paths)["prefix_equal"] == 8
        and len(recount(controls)[1]) == 8,
        "positive controls",
    )
    for mutation in [
        lambda x: x.update(bad_edge0=True),
        lambda x: x.update(unknown_label=x.pop("bad_edge0")),
        lambda x: x.update(reach4=1),
        lambda x: x.update(no_pr_outcome_saved_branch=None),
        lambda x: x.update(no_pr_outcome_sent_stuck=True),
        lambda x: x.update(overlap=True),
    ]:
        reject(interpretation, values, mutation)

    def reverse_ends(data):
        # Both words still appear once, but the helper order no longer implies that ending.
        a, b = data[k]["ab"], data[k]["ba"]
        for item in (a, b):
            item["receipt"] = not item["receipt"]
            item["word"] = "01234" if item["receipt"] else "0125"
            item["steps"] = item["steps"][:11] + ([3] if item["receipt"] else [])

    for mutation in [
        lambda x: x.pop(k),
        lambda x: x[k]["ba"].update(prefix="0" * 64),
        lambda x: x[later]["ba"].update(state=x[later]["ab"]["state"]),
        lambda x: x[k]["ba"].update(owner="object_1"),
        lambda x: x[k]["ab"].update(variables=94),
        lambda x: x[k]["ab"].update(log="!" * 64),
        reverse_ends,
    ]:
        reject(check_records, paths, mutation)
    for mutation in [
        lambda x: x["rows"][k].pop("cancel"),
        lambda x: x["rows"][k]["strict"].update(unknown="timeout"),
        lambda x: x["rows"][k]["cancel"]["answers"].update(saved_cancelled=False),
        lambda x: x["rows"][k]["optional"]["answers"].update(saved_skipped=1),
        lambda x: x["rows"][k]["both"]["answers"].update(sent_skipped=True),
    ]:
        reject(recount, controls, mutation)
    print("positive sets 3, rejected mutations 18")


if __name__ == "__main__":
    main()
