"""Bind concrete helper schedules to the paired branching and ending controls."""

import sys
from pathlib import Path

from paths246 import V, read, require, schedule


def check(path):
    results = read(path.read_bytes())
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
            require(item["receipt"] == (item["word"] == "01234"), "polarity")
            require(
                schedule(not early, swap, item["receipt"])
                == (item["steps"], item["common_until"], item["save_index"]),
                "actors",
            )
            require(
                all(
                    len(item[name]) == 64 for name in ("log", "xml", "state", "prefix")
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
