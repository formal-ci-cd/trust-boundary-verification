"""Audit aggregate abstentions, including all positions without a translation."""

from labels563 import D, V, digest, need
from probe563 import compare, read_file


def audit():
    compiler = read_file(V / "v560/comparison.json")["after"]
    labels = read_file(D / "label-counts.json")
    need(labels["parser"] == digest((D / "literal563.rb").read_bytes()), "parser")
    weights = read_file(D / "weights.json")
    for arm in ["free", "required"]:
        x = read_file(D / (arm + ".json"))
        need(x["compiler"] == compiler, "build")
        compare(x, arm == "required")
    for name, total, n, neg in [
        ("development", 100, 197, 136),
        ("evaluation", 302, 405, 188),
    ]:
        pop = labels[name]["pairs"]
        need(
            sum(pop.values()) == total
            and sum(weights[name].values()) == n
            and sum(
                v
                for k, v in weights[name].items()
                if k.split("_")[0] != k.split("_")[1]
            )
            == neg,
            "units",
        )
        for arm in ["aggregate", "supplement", "assumptions"]:
            d = read_file(D / (arm + ".json"))
            need(
                d["compiler"] == compiler and d["labels"] == labels["digest"], "version"
            )
            block = d[name]
            matrix = block["pairs"]
            for truth in ("overlap", "disjoint"):
                need(
                    sum(
                        matrix.get(truth + "/" + x, 0)
                        for x in [truth, "rejected", "unrepresented"]
                    )
                    == pop[truth],
                    "nonresponse",
                )
            scored = matrix["overlap/overlap"] + matrix["disjoint/disjoint"]
            need(
                scored == block["full_name_match"]
                and sum(matrix.values()) == pop["overlap"] + pop["disjoint"],
                "accuracy",
            )
            for pos, ref in zip(
                block["positions"], labels[name]["positions"], strict=True
            ):
                need(
                    set(pos) <= {"correct", "unrepresented", "rejected"}
                    and sum(pos.values()) == ref["static"],
                    "sites",
                )
            print(name, arm, scored, "/", total - pop["incomplete"], "coverage", total)


if __name__ == "__main__":
    audit()
