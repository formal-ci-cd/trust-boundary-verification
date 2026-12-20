"""Count receiver/settings/marker groups without calling them distinct repositories."""

import sys
from pathlib import Path
from collections import Counter, defaultdict
from family import read, require, groups, digest, emit, BITS, NAMES


def summarize(d):
    report = {}
    for serial in ("single", "double"):
        batch = d / serial
        variants, plan = groups(serial == "single")
        rows = read(batch / "rows.json")
        require(
            variants == read(batch / "groups.json") and variants.keys() == rows.keys(),
            "all inputs",
        )
        counts = Counter()
        by_type = defaultdict(Counter)
        for key, row in rows.items():
            require(
                digest(batch / key / "family.smv") == row["model"]
                and set(NAMES) == row["projection"].keys(),
                "synthesis",
            )
            answers = row["ctl"]["answer"]
            require(answers == row["sat"]["answer"] == row["reference"], "answers")
            require(
                answers["initial"] == "reach"
                and all(
                    answers["option_" + i] == "reach" for i in ["00", "01", "10", "11"]
                ),
                "all choices",
            )
            opts = plan[variants[key][0]]["options"]
            group = opts["medium"] + "/" + opts["origin"]
            classified = "".join(
                "1" if answers["hit_" + k] == "reach" else "0"
                for k in ["00", "01", "10", "11"]
            )
            require(("1" in classified) == (answers["place"] == "reach"), "union")
            counts["models"] += 1
            counts["source_models"] += 4
            counts["terms_per_method"] += len(answers)
            counts["some"] += "1" in classified
            counts["every"] += "0" not in classified
            counts["none"] += "1" not in classified
            counts["disabled"] += classified[0] == "1"
            by_type[group][classified] += 1
        report[serial] = dict(
            counts=counts,
            by_pattern=by_type,
            groups=digest(batch / "groups.json"),
            rows=digest(batch / "rows.json"),
        )
        print(serial, counts, dict(by_type))
    emit(d / "summary.json", report)


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
