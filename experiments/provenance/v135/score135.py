from pathlib import Path
from collections import Counter
import sys
from proof135 import V, read, digest, emit, NAMES, require, PINS


def main(s, local=False):
    ref = read(s / "stage131/summary.json" if local else V / "v131/summary.json")
    groups = {}
    for mode in PINS:
        past = s / "stage131" / mode / "rows.json"
        current = s / "stage135" / mode / "rows.json"
        plan = s / "stage131" / (mode + ".json")
        require(
            digest(past) == ref[mode]["rows"] and digest(plan) == ref[mode]["plan"],
            mode,
        )
        before = read(past)
        now = read(current)
        data = read(plan)
        require(data.keys() == now.keys() == before.keys(), mode)
        count = Counter()
        for k, r in now.items():
            count["models"] += 1
            old = before[k]
            identical = r["ids"] == {
                "pair.smv": old["model"],
                "pair.smv.map.json": old["mapping"],
            }
            require(identical == r["identical"], k)
            count["identical"] += identical
            if data[k]["setting"] == "off" or mode != "present":
                require("proof" not in r, k)
                continue
            p = r["proof"]
            count[p["status"]] += 1
            if p["status"] != "ok":
                continue
            v = p["answers"]
            count["same_four"] += [v[q] for q in NAMES] == old["full"]
            count["history_and_binding_checks"] += p["valid"]
            for n in ("missing", "unlinked", "wrong_right"):
                count[n] += v[n] == "reach"
            if v["placed"] == "reach":
                count["placed"] += 1
                count["write"] += v["write"] == "reach"
                count["placed_has_prior"] += v["missing"] == "unreachable"
                count["swappable"] += "swapped" in v
                count["separated_from_other"] += v.get("swapped") == "reach"
        groups[mode] = dict(counts=count, rows=digest(current))
        print(mode, count)
    emit(s / "stage135/summary.json", groups)


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--local" in sys.argv)
