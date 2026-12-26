"""Match both runs to all previously recorded truth values, and include result derivation cost."""

from statistics import median

from time479 import D, check, read, require, scale


def main():
    ratios = {"chain": [], "wide": [], "subset": [], "all": []}
    times = []
    for g in scale.PHASES:
        doc = read((D / f"{g}.json").read_bytes())
        check(g, doc)
        prior = read((D.parent / "v459" / f"{g}.json").read_bytes())
        require(doc["tools"] == prior["tools"], g)
        for k, r in sorted(doc["rows"].items()):
            ref = prior["rows"][k]
            require(r["source"] == [ref["model"], ref["mapping"]], k)
            require(
                all(
                    ref["answers"][name] is not value
                    for name, value in r["all"]["values"].items()
                ),
                k,
            )
            times.append(r["derive_ns"])
            left = r["all"]["elapsed_ms"]
            right = r["subset"]["elapsed_ms"] + r["derive_ns"] / 1e6
            ratios[k.split("-")[1]].append(right / left)
            ratios[r["schedule"][0]].append(right / left)
            print(k, left, right, right / left)
    for label, vals in (ratios | {"total": ratios["chain"] + ratios["wide"]}).items():
        print(label, len(vals), median(vals), sum(v < 1 for v in vals))
    print("max derivation ns", max(times))


if __name__ == "__main__":
    main()
