"""Recount already extracted references, without executing any workflow."""

import json
import sys
from collections import Counter
from pathlib import Path

from review import HERE, OLD, UPLOAD, V700, read, require


def affected(rows):
    output = {}
    counts = Counter()
    for label in ("action-contract", "artifact-format"):
        sample = [s for row in rows for s in row["sites"] if s["cause"] == label]
        output[label] = Counter(s["ref"] for s in sample)
        for s in sample:
            action, ref = s["ref"].split("@")
            if label == "artifact-format":
                require(
                    action == UPLOAD and ref in ("v7", V700) and s["archive_off"],
                    "format",
                )
                counts["nonarchive"] += 1
            elif ref == "main":
                counts["moving_main"] += 1
            elif ref in ("v1", "v2", "v3", OLD):
                counts["old_generation"] += 1
            elif (action, ref) == (UPLOAD, "v7.0.0"):
                counts["same_revision"] += 1
            else:
                require(
                    (action, ref) in [(UPLOAD, "v4.3.5"), (UPLOAD + "/merge", "v4")],
                    "variant",
                )
                counts["distinct_profile"] += 1
    require(
        sum(output["action-contract"].values()) == 28
        and sum(output["artifact-format"].values()) == 8,
        "group count",
    )
    return {**output, "groups": counts}


if __name__ == "__main__":
    d = Path(sys.argv[1])
    data = affected(read(d / "table/local.json"))
    if len(sys.argv) > 2:
        with Path(sys.argv[2]).open("x") as f:
            json.dump(data, f, sort_keys=True, indent=2)
            f.write("\n")
    else:
        require(data == read(HERE / "locations.json"), "recount")
    print(data["groups"])
