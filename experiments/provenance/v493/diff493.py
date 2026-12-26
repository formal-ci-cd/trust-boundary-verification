"""Find state/input coordinates with multiple values under identical fixed states."""

from collections import Counter

from repeat493 import D, base, check, gzip, initial, read, require


def audit():
    xs, actors = initial(gzip.decompress((base / "fixed.xml.gz").read_bytes()))
    doc = read(gzip.decompress((D / "results.json.gz").read_bytes()))
    check(doc)
    inputs = [r["values"][k]["inputs"] for r in doc["rows"] for k in ("all", "free")]
    require(len(inputs) == 48 and all(len(v) == len(actors) for v in inputs), "count")
    kinds = Counter()
    where = Counter()
    for t, vals in enumerate(zip(*inputs, strict=True)):
        require(all(v.keys() == vals[0].keys() and len(v) == 7 for v in vals), "scope")
        for n in vals[0]:
            if len({v[n] for v in vals}) == 1:
                continue
            kinds[n] += 1
            j, pc = {
                "choice_j64_s0": (64, "s0"),
                "artifact_delete_j0_s5": (0, "s5"),
                "artifact_delete_j0_s6": (0, "s6"),
                "artifact_delete_j0_s7": (0, "s7"),
            }[n]
            where[
                "other_job"
                if int(actors[t]) != j + 1
                else "other_step"
                if xs[t][f"pc_j{j}"] != pc
                else "own"
            ] += 1
    require(where["own"] == 0, "active input differs")
    print(kinds, where)


if __name__ == "__main__":
    audit()
