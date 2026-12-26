"""Match each changed sequence to the old rejected input, including duplicate witness paths."""

import gzip
from collections import Counter

from verify430 import STAGES, D, check, read, require


def compare():
    totals = Counter()
    for stage in STAGES:
        old = read(gzip.decompress((D.parent / f"v429/{stage}.json.gz").read_bytes()))
        new = read(gzip.decompress((D / (stage + ".json.gz")).read_bytes()))
        check(stage, new)
        require(old.keys() == new["rows"].keys(), "cohort")
        for k, row in new["rows"].items():
            previous = old[k]
            bindings = previous["cases"]["scale" if stage == "scale" else "ag"]
            require(row["paths"].keys() == bindings.keys(), "same negatives")
            for name, (steps, same_states, same_inputs, xml, log, site) in row[
                "paths"
            ].items():
                prior = previous["trials"][bindings[name]]
                require(
                    steps == prior[0]
                    and same_states is True
                    and same_inputs is (prior[2] is None),
                    "same repair set",
                )
                totals["unchanged" if same_inputs else "changed"] += 1
                totals["transitions"] += steps
    return totals


if __name__ == "__main__":
    print(compare())
