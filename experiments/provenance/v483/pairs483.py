"""Change the error tolerance of only the first download, for each dependent receiver policy."""

from collections import Counter

from trial483 import TOTAL, D, at, encode, inputs, key, load, registered, require, score


def direction(a, b):
    return int(b) - int(a)


def analyse():
    reg = registered()
    rows = {}
    for g in ("pilot", "rest"):
        doc = load(D / (g + ".json.gz"))
        require(not score(g, doc, reg), g)
        rows.update(doc["rows"])
    result = {}
    examples = {}
    raw = set()
    for i in range(TOTAL):
        a = at(i)
        y = inputs(*a)
        raw.add((y["source.yml"], y["reader.yml"]))
        if a[-1] == "1":
            continue
        b = (*a[:-1], "1")
        p = inputs(*b)
        require(
            y["reader.yml"].count(b"continue-on-error: false") >= 1
            and {
                **y,
                "reader.yml": y["reader.yml"].replace(
                    b"continue-on-error: false", b"continue-on-error: true", 1
                ),
            }
            == p,
            "sole change",
        )
        u = rows[key(*a)]["answers"]
        v = rows[key(*b)]["answers"]

        def generation(vec, job, names=a[5]):
            start = 3 + 18 * "ab".index(names[job])
            return vec[start : start + 18]

        def any_receipt(z):
            # Each recipient has exactly one dedicated producer. G or P suffices.
            return any(z[8 + mask] == "1" for mask in (1, 2, 3, 5, 6, 7))

        require(generation(u, 0) == generation(v, 0), (a, "first recipient"))
        x, y2 = generation(u, 1), generation(v, 1)
        delta = direction(any_receipt(x), any_receipt(y2))
        t = result.setdefault(a[4], Counter())
        t.update(
            pairs=1,
            changed=int(x != y2),
            second_plus=int(delta > 0),
            second_minus=int(delta < 0),
            same_reach_changed_set=int(delta == 0 and x != y2),
        )
        for j, label in enumerate(("restore", "write", "boundary")):
            if u[j] != v[j]:
                kind = label + ("_gain" if v[j] == "1" else "_loss")
                t[kind] += 1
                examples.setdefault((a[4], kind), [key(*a), u[:3], v[:3]])
        if x != y2 and u[:3] == v[:3]:
            t["same_three_changed_set"] += 1
            examples.setdefault((a[4], "same_three"), [key(*a), u, v])
    require(
        len(rows) == TOTAL
        and len(result) == 5
        and all(t["pairs"] == 144 for t in result.values()),
        "pairs",
    )
    return {
        "rows": result,
        "examples": {d + "_" + l: v for (d, l), v in examples.items()},
        "yaml_pairs": len(raw),
        "models": len({r["model"] for r in rows.values()}),
    }


if __name__ == "__main__":
    out = analyse()
    p = D / "pairs.json"
    if not p.exists():
        with p.open("xb") as f:
            f.write(encode(out))
    require(p.read_bytes() == encode(out), "pairs")
    print(encode(out).decode())
