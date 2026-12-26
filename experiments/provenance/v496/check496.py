"""Independent single-name graph, matched entry checks, and a two-name counterexample."""

import json
from collections import Counter
from itertools import permutations, product


def need(ok, context):
    if not ok:
        raise ValueError(context)


def dags(n):
    arcs = tuple(permutations(range(n), 2))
    for bits in product((0, 1), repeat=len(arcs)):
        edges = {e for e, flag in zip(arcs, bits, strict=True) if flag}
        if any(all(p.index(i) < p.index(j) for i, j in edges) for p in permutations(range(n))):
            yield tuple(tuple(a for a, b in edges if b == j) for j in range(n))


def graph(parents, modes, fixed, allow, split, names):
    """One slot per name. D includes both successful writes and tolerated failures."""
    n = len(parents)
    slots = tuple(sorted(set(names)))
    slot = tuple(slots.index(name) for name in names)
    entries = [set() for _ in range(n)]
    memo = {}

    def actions(pc, store, i):
        stage = pc[i]
        if stage == "e":
            if any(pc[j] in "euc" for j in parents[i]):
                return
            if any(pc[j] != "D" for j in parents[i]):
                yield "Z", store
                return
            yield "u", store
            if not fixed:
                yield "F", store
            return
        if stage not in "uc":
            return
        k = slot[i]
        vacant = store[:k] + (-1,) + store[k + 1:]
        replacement = stage == "u" and modes[i] == "R"
        if replacement and split:
            yield "c", vacant
            yield "c", store
            return
        failure = "D" if allow and i in (1, 3) else "F"
        if store[k] >= 0:
            yield failure, store
            if not replacement:
                return
        yield "D", store[:k] + (i,) + store[k + 1:]
        if not fixed:
            yield failure, vacant

    def complete(pc, store):
        state = pc, store
        if state in memo:
            return memo[state]
        if set(pc) <= set("DFZ"):
            results = {(store, "F" if "F" in pc else "S")}
        else:
            results = set()
            for i in range(n):
                for step, after in actions(pc, store, i):
                    child = pc[:i] + step + pc[i + 1:], after
                    if after[slot[i]] == i and store[slot[i]] != i:
                        entries[i].add(child)
                    results.update(complete(*child))
        need(results, state)
        memo[state] = results
        return results

    final = complete("e" * n, (-1,) * len(slots))
    saved = [{s: frozenset(result if i in storage else "X" for storage, result in memo[s])
              for s in entries[i]} for i in range(n)]
    sent = [{result for storage, result in final if i in storage} for i in range(n)]
    memo.clear()
    return saved, sent, sorted(final)


def outcomes(options, i, fixed, reader, permit):
    labels = set()
    for status in options:
        if status == "X":
            labels.add("M")
            continue
        jobs = [(r if fixed else r + "-") if g in ("A", status) else "-"
                for g, r in zip(reader[:2], reader[2:], strict=True)]
        for pair in product(*jobs):
            if pair == ("-", "-"):
                labels.add("M")
            elif "w" in pair and not (permit and i in (1, 3)):
                labels.add("G")
            else:
                labels.add("P")
    return "".join(c for c in "GPM" if c in labels)


def profile(result, i, fixed, reader):
    families = []
    initial = []
    for phase in (list(result[0][i].values()), sorted(result[1][i])):
        exact = set()
        shared = False
        for t in (False, True):
            labels = {outcomes(s, i, fixed, reader, t) for s in phase}
            exact.update(labels)
            shared |= {"G", "P"} <= set("".join(labels))
        families.append("".join("1" if s in exact else "0"
                                for s in ("", "G", "P", "GP", "M", "GM", "PM", "GPM")))
        initial.append("1" if shared else "0")
    return families + ["".join(initial)]


def sweep():
    c = Counter()
    for n, total in enumerate((1, 3, 25), 1):
        orders = list(dags(n))
        need(len(orders) == total, n)
        for pred, modes, fixed, allow in product(orders, product("NR", repeat=n),
                                                (False, True), (False, True)):
            atomic, split = [graph(pred, modes, fixed, allow, div, ("report",) * n)
                             for div in (False, True)]
            c["sender_pairs"] += 1
            for i, states in enumerate(atomic[0]):
                for state, endings in states.items():
                    need(split[0][i].get(state) == endings, (pred, modes, state))
                    c["matched_entries"] += 1
                c["additional_entry_states"] += len(split[0][i].keys() - states.keys())
            for receiver, permit in product(("SFrw", "AFrw"), (False, True)):
                c["pairs_with_concrete_token"] += 1
                for i, states in enumerate(atomic[0]):
                    old = {outcomes(v, i, fixed, receiver, permit) for v in states.values()}
                    new = {outcomes(v, i, fixed, receiver, permit) for v in split[0][i].values()}
                    need(old <= new, (pred, modes, receiver, i, old, new))
                    c["generation_pairs"] += 1
                    c["strict_inclusions"] += old < new
    return dict(c)


def examples():
    simple = [graph(((), ()), "NR", True, False, div, ("report", "report"))
              for div in (False, True)]
    strict = [profile(r, 0, True, "SFrw") for r in simple]
    need(strict == [["00000100", "01000000", "00"],
                    ["01000100", "01000000", "00"]], strict)
    other = [graph(((3,), (3,), (3,), ()), "NRNN", True, True, div,
                   ("side", "side", "side", "report")) for div in (False, True)]
    profiles = [profile(r, 3, True, "SFrw") for r in other]
    need(profiles == [["01100000", "01100000", "00"],
                      ["00110000", "01100000", "11"]], profiles)
    need(all(storage[0] == 3 for r in other for storage, _ in r[2]), "d must survive")
    need([r[1][3] for r in other] == [{"F"}, {"S", "F"}], "sender conclusions")
    return {"strict_inclusion_a": strict, "two_names_d": profiles,
            "terminal_report_side_and_conclusion": [r[2] for r in other]}


if __name__ == "__main__":
    print(json.dumps({"single_name": sweep(), "examples": examples()}, indent=2, sort_keys=True))
