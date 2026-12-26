"""Compare only complete paired rows. Require shared input bytes and the reproduced layout."""

from collections import Counter

from dependency511 import V, check, read, require

total = Counter()
for g in ("pilot", "rest"):

    def ledger(n, g=g):
        return read((V / f"v{n}/{g}.json").read_bytes())

    doc = ledger(511)
    check(g, doc)
    src = ledger(506)["rows"]
    for name, rust in ledger(513)["rows"].items():
        x, y = (doc["rows"][name + "-" + arm] for arm in ("base", "adjacent"))
        require(
            x["model"] == y["model"] == src[name]["probe"] == rust["model"]
            and rust["order"] == y["order"]
            and rust["positive"] == y["answers"],
            name,
        )
        total.update(reproduced=len(y["answers"]))
        if "answers" not in x:
            require(x["unknown"] == "timeout", name)
            total.update(censored=1)
            continue
        require(x["answers"] == y["answers"] == src[name]["positive"], name)
        total.update(
            pairs=1,
            matched=len(x["answers"]),
            shorter=int(x["elapsed_ms"] > y["elapsed_ms"]),
        )
print(total)
