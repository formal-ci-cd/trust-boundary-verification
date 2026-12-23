"""Bind concrete helper schedules to the paired branching and ending controls."""

import re
import sys
from pathlib import Path

from paths246 import V, design, read, require, schedule


def check(path):
    return check_records(read(path.read_bytes()))


def check_records(results):
    table = design()
    ref = read((V / "v234/results.json").read_bytes())["rows"]
    wanted = {
        k for k in ref if ref[k.rsplit("-", 1)[0] + "-early"]["observed"]["branch"]
    }
    require(results.keys() == wanted and len(wanted) == 16, "selection")
    counter = 0
    for k, row in results.items():
        expected = ref[k]["observed"]
        require(
            row["model"] == ref[k]["smv"] and expected["yes"] and expected["no"], "raw"
        )
        left, right = row["ab"], row["ba"]
        require({left["word"], right["word"]} == {"01234", "0125"}, "words")
        early = k.endswith("-early")
        for label in ["state", "prefix"]:
            require((left[label] == right[label]) == early == expected["branch"], label)
        counter += int(early)
        for swap, item in enumerate([left, right]):
            require(
                item["owner"] == ("object_2" if swap else "object_1")
                and item["variables"] == 95,
                "slots",
            )
            a, b, same, gate, _ = table[k]["args"]
            succeeds = (a if swap else b) == "C"
            require(
                same
                and item["receipt"] is (item["word"] == "01234")
                and item["receipt"] is (succeeds == (gate == "success")),
                "polarity",
            )
            require(
                schedule(not early, swap, item["receipt"])
                == (item["steps"], item["common_until"], item["save_index"]),
                "actors",
            )
            require(
                all(
                    re.fullmatch("[0-9a-f]{64}", item[name])
                    for name in ("log", "xml", "state", "prefix")
                ),
                "record",
            )
    return {
        "models": len(results),
        "paths": 2 * len(results),
        "prefix_equal": counter,
        "prefix_different": len(results) - counter,
    }


if __name__ == "__main__":
    print(
        check(
            Path(sys.argv[1])
            if len(sys.argv) > 1
            else Path(__file__).with_name("results.json")
        )
    )
