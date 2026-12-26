"""Alternate rule: echo failure sets h, then skipping the last upload ends the job."""

import json
from collections import Counter
from itertools import product

from finite485 import (
    chain, closure, compose, dags, defects, explore, need, observe, visible,
)


def deferred(pred):
    def moves(s):
        for j, stage in enumerate(s):
            if stage == "w":
                if any(s[p] not in "SFZ" for p in pred[j]):
                    continue
                targets = "e" if all(s[p] == "S" for p in pred[j]) else "Z"
            elif stage == "e":
                targets = "uh"  # h is not a finished job, but its failure is inevitable.
            elif stage == "h":
                targets = "F"
            elif stage == "u":
                targets = "SF"
            else:
                continue
            for t in targets:
                yield s[:j] + t + s[j + 1:]

    return explore({"w" * len(pred)}, moves, visible)


def project(s):
    if visible(s) != "busy":
        return visible(s)
    if "h" in s or "F" in s:
        return "committed"
    if s.count("S") == len(s) - 1 and "u" in s:
        return "last_upload"
    return "before"


def reduced():
    exits = {
        "before": {"last_upload", "committed"},
        "last_upload": {"success", "failure"},
        "committed": {"failure"},
        "success": set(),
        "failure": set(),
    }
    return explore({"before"}, exits.get, lambda s: "busy" if exits[s] else s)


def first_exits(system, s, mapping):
    graph = system[0]
    same = {u for u in graph if mapping(u) == mapping(s)}
    inner = {u: graph[u] & same for u in same}
    return sorted({mapping(w) for u in closure(inner, [s]) for w in graph[u] - same})


def controls(single):
    def by_count(s):
        if project(s) in ("success", "failure", "committed"):
            return project(s)
        return "one" if s.count("S") == len(s) - 1 else "many"

    naive = {s: first_exits(single, s, by_count) for s in ("e", "u")}
    need(naive["e"] != naive["u"], "one remaining is not uniform")

    def six(s):
        if project(s) == "before":
            return "last_echo" if s.count("S") == len(s) - 1 else "many"
        return project(s)

    independent = deferred([set(), set()])
    linked = deferred([set(), {0}])
    exits = {s: first_exits(independent, s, six) for s in ("ww", "uu")}
    exits["chain ww"] = first_exits(linked, "ww", six)
    need(exits["ww"] != exits["uu"] and exits["ww"] != exits["chain ww"],
         "merely splitting the one-job class")

    def busy(system):
        return observe(compose(system, "busy", False, "off"))

    later, earlier = busy(single), busy(chain(1, False))
    changes = sorted(k for k in later if later[k] != earlier[k])
    need(changes == ["saved_only_G"] and later["saved_only_G"], "deferred witness")
    return {"count": naive, "six": exits, "single_immediate_vs_deferred": changes}


def check():
    small = reduced()
    one = deferred([set()])
    two = deferred([set(), {0}])
    counts = Counter()
    for n, expected in enumerate((1, 3, 25, 543), 1):
        orders = list(dags(n))
        need(len(orders) == expected, n)
        for pred in orders:
            full = deferred(pred)
            h = {s: project(s) for s in full[0]}
            need(not defects(full, small, h), ("projection", pred))
            counts.update(DAGs=1, states=len(full[0]))
            if n > 3:
                continue
            for config in product(("any", "busy", "success", "failure"), (False, True), ("off", "both")):
                system = compose(full, *config)
                q = compose(small, *config)
                mapping = {(m, a, t): (m, h[a], t) for m, a, t in system[0]}
                need(not defects(system, q, mapping), (pred, config))
                values = observe(system)
                need(values == observe(q) == observe(compose(one, *config))
                     == observe(compose(two, *config)), ("questions", pred, config))
                counts.update(products=1, product_states=len(system[0]), questions=len(values))
    return {"totals": dict(counts), "controls": controls(one)}


if __name__ == "__main__":
    print(json.dumps(check(), sort_keys=True, indent=2))
