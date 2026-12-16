"""Classify generated receipt sites. No security verdicts and no repository code execution."""

from collections import Counter, defaultdict

from long_order import check


def classify(m):
    jobs = m["ir"]["jobs"]
    names = defaultdict(set)
    for i, j in enumerate(jobs):
        names[(j["run"], j["id"])].add(i)
    direct = {
        j: set().union(*(names[(job["run"], dep)] for dep in job["needs"]))
        for j, job in enumerate(jobs)
    }
    transitive = {j: set(x) for j, x in direct.items()}
    for values in transitive.values():
        todo = list(values)
        while todo:
            p = todo.pop()
            more = direct[p] - values
            todo.extend(more)
            values.update(more)

    def relation(o, r):
        if o.get("initial"):
            return "inventory"
        j, k = o["job"], r["job"]
        if jobs[j]["run"] != jobs[k]["run"]:
            return "cross-run"
        if j == k:
            if o["post"]:
                return "same-post"
            return "same-forward" if o["step"] < r["step"] else "same-not-before"
        if j in direct[k]:
            return "needs"
        if j in transitive[k]:
            return "ancestor"
        if k in transitive[j]:
            return "reverse"
        return "unordered"

    objs = {o["id"]: o for o in m["objects"]}
    entries = {}
    unique = set()
    sources = defaultdict(set)
    targets = defaultdict(set)
    before = defaultdict(set)
    after = defaultdict(set)
    for r in m.get("object_receipts", []):
        o = objs[r["object"]]
        label = ("C" if o["cache"] else "A") + "." + relation(o, r)
        check(r["received"] not in entries, "duplicate observation")
        entries[r["received"]] = label
        unique.add((r["object"], r["job"], r["step"]))
        sources[(r["job"], r["step"])].add(r["object"])
        targets[r["object"]].add((r["job"], r["step"]))
        before[r["job"]].add((r["step"], label[0]))
        if not o.get("initial"):
            after[o["job"]].add((o["step"], o["post"], label[0]))
    media = "".join(sorted({v[0] for v in entries.values()}))
    potential = {
        x + y
        for j in before
        for step, x in before[j]
        for save, post, y in after[j]
        if post or step < save
    }
    return {
        "category": media or ("save-only" if objs else "no-object"),
        "entries": entries,
        "labels": Counter(entries.values()),
        "links": len(unique),
        "multi_source": any(len(x) > 1 for x in sources.values()),
        "multi_target": any(len(x) > 1 for x in targets.values()),
        "relay_candidates": sorted(potential),
    }


def test():
    jobs = [{"run": 0, "id": "j" + str(i), "needs": []} for i in range(6)]
    jobs[1]["needs"] = ["j0"]
    jobs[2]["needs"] = ["j1"]
    jobs[4]["run"] = 1
    base = {"id": "a", "job": 0, "step": 1, "post": False, "cache": False}
    objs = [
        base,
        dict(base, id="b", job=2, cache=True),
        dict(base, id="c", post=True, cache=True),
        dict(base, id="d", initial=True, job=None, cache=True),
    ]
    targets = [
        ("a", 0, 2),
        ("a", 0, 0),
        ("a", 1, 0),
        ("a", 2, 0),
        ("a", 3, 0),
        ("a", 4, 0),
        ("b", 1, 0),
        ("c", 0, 0),
        ("d", 3, 0),
    ]
    receipts = [
        {"job": j, "step": s, "object": o, "received": str(n)}
        for n, (o, j, s) in enumerate(targets)
    ]
    a = classify({"ir": {"jobs": jobs}, "objects": objs, "object_receipts": receipts})
    check(
        list(a["entries"].values())
        == [
            "A.same-forward",
            "A.same-not-before",
            "A.needs",
            "A.ancestor",
            "A.unordered",
            "A.cross-run",
            "C.reverse",
            "C.same-post",
            "C.inventory",
        ],
        "relation",
    )
    check(a["multi_source"] and a["multi_target"] and a["category"] == "AC", "axes")
    check("AC" in a["relay_candidates"], "candidate")


if __name__ == "__main__":
    test()
