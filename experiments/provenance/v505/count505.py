"""Measure the minimum queued jobs per observed exact family. Compare to the complete original answers."""

import gzip
import sys
from collections import Counter
from hashlib import sha256
from itertools import chain

from measure505 import (
    TOOLS,
    D,
    at,
    earlier,
    encode,
    groups,
    inputs,
    marginal,
    measured,
    read,
    require,
    sha,
    signature,
    sources,
)


def collect():
    from inputs468 import key
    from pairs468 import legacy
    answers, models, _ = measured()
    reg = read((D / "registry.json").read_bytes())
    revision = read((D / "revision.json").read_bytes())
    require(
        revision == {**reg, "sources": sources()} and reg["previous_differences"] == [],
        "revision",
    )
    require(
        [k for k in sources() if reg["sources"][k] != sources()[k]]
        == ["measure505.py"],
        "scope",
    )
    old = {s: legacy(s) for s in set(answers)}
    digest = sha256()
    inventory = sha256()
    counts = Counter()
    by_min = Counter()
    records = Counter()
    extra_only = Counter()
    examples = {}
    tiers = Counter()
    digests = set()
    for g in ("pilot", "rest"):
        data = read(gzip.decompress((D / (g + ".json.gz")).read_bytes()))
        report = data["report"]
        rows = data["rows"]
        require(
            report["tools"] == TOOLS
            and report["sources"] == sources()
            and not report["issues"]
            and report["answers"] == sha(encode(rows))
            and report["counts"]
            == {"complete": len(rows), "questions": len(rows) * 128, "different": 0},
            g,
        )
        for (a, i), (idx, got, h) in zip(
            chain.from_iterable(groups(g)), rows, strict=True
        ):
            require(
                idx == i
                and len(bytes.fromhex(h)) == 32
                and marginal(got) == earlier(answers[i]),
                i,
            )
            digests.add(h)
            args = at(i)
            source = signature(inputs(*args))
            inventory.update(encode([a, i, source, models[i]]))
            digest.update(encode([a, i, source, models[i], got]))
            diff = 0
            wait = set()
            newonly = old[answers[a]] == old[answers[i]]
            for slot, bit in enumerate(earlier(answers[a])):
                generation, mask = divmod(slot, 8)
                where = got[4 * slot : 4 * slot + 4]
                if bit == "1":
                    require("1" in where, (a, i, "lost"))
                    counts["present_before"] += 1
                if "1" not in where:
                    continue
                n = where.index("1")
                counts["present_after"] += 1
                tiers[n] += 1
                if bit == "1":
                    continue
                counts["novel"] += 1
                wait.add(n)
                by_min[n] += 1
                records[where] += 1
                if newonly:
                    extra_only[n] += 1
                did_save = (
                    "1" in earlier(answers[a])[generation * 8 : generation * 8 + 8]
                )
                if did_save:
                    counts[f"prior_save_min{n}"] += 1
                diff += 1
                examples.setdefault(
                    f"{n}-prior{int(did_save)}-legacySame{int(newonly)}",
                    [a, i, key(*args), generation, mask, where],
                )
            counts["pairs"] += 1
            if diff:
                counts["pairs_with_new"] += 1
                counts["minima_" + "".join(map(str, sorted(wait)))] += 1
                if newonly:
                    counts["legacy_equal"] += 1
            elif newonly:
                require(answers[a] == answers[i], (a, i, "unexpected difference"))
    require(
        inventory.hexdigest() == reg["inputs"]
        and digest.hexdigest() == reg["predictions"],
        "forecast",
    )
    return {
        "counts": dict(counts),
        "new_minimum": dict(by_min),
        "new_count_patterns": dict(records),
        "all_minimum": dict(tiers),
        "new_minimum_legacy_equal": dict(extra_only),
        "examples": examples,
        "probe_models": len(digests),
    }


if __name__ == "__main__":
    report = collect()
    path = D / "summary.json"
    if sys.argv[1:] == ["--write"]:
        with path.open("xb") as f:
            f.write(encode(report))
    require(path.read_bytes() == encode(report), "summary")
    print(report)
