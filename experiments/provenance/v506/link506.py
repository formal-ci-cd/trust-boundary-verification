"""Bind raw anchored checkpoints and alternate-order probes without imputing missing answers."""

from collections import Counter

from panel506 import V, check, read, registration, require


def rows(n, g):
    return read((V / f"v{n}/{g}.json").read_bytes())


def compare():
    counts = Counter()
    plan = registration()
    for g in ("pilot", "rest"):
        doc = rows(506, g)
        counts.update(check(g, doc))
        src = doc["rows"]
        for k, r in src.items():
            counts.update(
                planned=len(plan["rows"][k][1]),
                positive=sum(r.get("positive", {}).values()),
            )
        anchors = rows(510, g)["rows"]
        require(
            anchors.keys()
            == {
                f"{k}-{kind}-{n}"
                for k in range(1, 7)
                if (k <= 2) == (g == "pilot")
                for kind, n in (("split", k), ("split", k - 1), ("bypass", k))
            },
            g,
        )
        for name, r in anchors.items():
            base = src[name.rsplit("-", 1)[0]]
            require((r["model"], r["map"]) == (base["model"], base["mapping"]), name)
            counts.update(anchors=1)
        alt = rows(513, g)["rows"]
        require(
            alt.keys()
            == {k for k in src if not k.startswith("1-") and not k.endswith("-atomic")},
            g,
        )
        for name, r in alt.items():
            base = src[name]
            require(
                r["model"] == base["probe"] and r["positive"] == plan["rows"][name][1],
                name,
            )
            if "positive" in base:
                require(r["positive"] == base["positive"], name)
                counts.update(shared=1, matched=len(r["positive"]))
            else:
                require(base["unknown"] == "timeout", name)
                counts.update(alternative_only=len(r["positive"]))
    require(
        counts["planned"] == counts["answers"] + counts["alternative_only"], "coverage"
    )
    print(counts)


if __name__ == "__main__":
    compare()
