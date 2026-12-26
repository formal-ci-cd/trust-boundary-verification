"""Use only complete rows and match the full model bit order across three experiments."""

from collections import Counter

from cache512 import V, read, require, restore


def load(n):
    rows = {}
    for g in ("pilot", "middle", "large") if n == 459 else ("pilot", "rest"):
        group = read((V / f"v{n}/{g}.json").read_bytes())["rows"]
        require(rows.keys().isdisjoint(group), g)
        rows.update(group)
    return rows


def compare():
    full = {**load(459), **load(477)}
    subset = load(502)
    limits = load(512)
    counts = Counter()
    for n, r in subset.items():
        original = full[n]
        require(all(r[t] == original[t] for t in ("model", "mapping")), n)
        if "truth" not in r or "answers" not in original:
            counts["unpaired"] += 1
            continue
        observed = {**r["truth"], **restore(r["truth"])}
        require(
            original["order"] == r["order"]
            and len(observed) == 131
            and all(original["answers"][q] is not v for q, v in observed.items()),
            n,
        )
        counts.update(full_pairs=1, matched=len(observed))
        if int(n[:2]) >= 56:
            counts.update(
                larger=1, shorter=int(r["elapsed_ms"] < original["elapsed_ms"])
            )
    for key, r in limits.items():
        n, arm = key.rsplit("-", 1)
        a = full[n]
        require(
            a["model"] == r["model"]
            and a.get("order", a.get("expected_order")) == r["order"],
            key,
        )
        if "truth" not in r:
            continue
        if arm == "1" and "truth" in limits[n + "-4"]:
            second = limits[n + "-4"]
            require(r["truth"] == second["truth"], n)
            counts.update(limit_pairs=1, limit_direct=len(r["truth"]))
        if "answers" in a:
            require(
                all(
                    a["answers"][q] is not v
                    for q, v in {**r["truth"], **restore(r["truth"])}.items()
                ),
                key,
            )
            counts.update(limit_vs_full=1)
        if n in subset and "truth" in subset[n]:
            require(subset[n]["truth"] == r["truth"], key)
            counts.update(limit_vs_subset=1)
    print(counts)


if __name__ == "__main__":
    compare()
