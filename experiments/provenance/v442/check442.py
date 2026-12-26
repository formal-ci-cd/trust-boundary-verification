"""Replay every sender order with assigned outcomes; compare to the state-space calculation."""

from collections import Counter, defaultdict
from itertools import combinations, product

from design442 import (
    ALTERNATIVES, D, MODES, ORDERS, PILOT, alternatives, cases,
    encode, graph, key, predict, settings, sha, snapshot,
)


def need(ok, context):
    if not ok:
        raise ValueError(context)


def schedules(order, modes, split):
    # Ordinary job: echo / upload. Split replacement: echo / delete / create.
    lengths = [3 if split == "1" and m == "R" else 2 for m in modes]
    positions = range(sum(lengths))
    for first in combinations(positions, lengths[0]):
        schedule = tuple(int(k not in first) for k in positions)
        if order == "free" or tuple(sorted(schedule, reverse=order == "ba")) == schedule:
            yield schedule


def enumerate_orders(order, modes, split, delete, fixed):
    ok = (True,) if fixed == "1" else (True, False)
    remove = (True,) if delete == "1" else (True, False)
    saved = [defaultdict(set), defaultdict(set)]
    sent = [set(), set()]
    for schedule in schedules(order, modes, split):
        for e0, e1, u0, u1, d0, d1 in product(ok, ok, ok, ok, remove, remove):
            prepared, uploaded, deleted = (e0, e1), (u0, u1), (d0, d1)
            seen = [0, 0]
            alive = None
            failed = set()
            history, deposits = [], []
            for i in schedule:
                if i in failed or (failed and order != "free"):
                    continue
                seen[i] += 1
                if seen[i] == 1:
                    history.append((i, "echo", prepared[i]))
                    if not prepared[i]:
                        failed.add(i)
                    continue
                if modes[i] == "R" and seen[i] == 2:
                    if deleted[i]:
                        alive = None
                    history.append((i, "delete", alive))
                    if split == "1":
                        continue
                if alive is not None or not uploaded[i]:
                    history.append((i, "failure"))
                    failed.add(i)
                else:
                    alive = i
                    history.append((i, "success"))
                    deposits.append((i, tuple(history)))
            end = alive, "F" if failed else "S"
            for i, past in deposits:
                saved[i][past].add(end)
            if alive is not None:
                sent[alive].add(frozenset({end}))
    return {
        (i, phase): set(map(frozenset, saved[i].values())) if phase == "saved" else sent[i]
        for i, phase in product(range(2), ("saved", "sent"))
    }


def check():
    for path, table, pin in (
        ("expected.json", snapshot(), "b92998a9ffba0a4b1694ddaa727c1bbf6edd98f8de4f6239075f4f25ff84f116"),
        ("alternatives.json", alternatives(), "e4b8fc1f4c5138aeeb552d9a4de738653edce86e9487ae75eb8592755d3cd497"),
    ):
        raw = (D / path).read_bytes()
        need(sha(raw) == pin and raw == encode(table), path)
    for group in product(ORDERS, MODES, "01", "01", "01"):
        expected = enumerate_orders(*group)
        got = {p: set(map(frozenset, ends)) for p, ends in graph(*group, "main").items()}
        need(got == expected, (group, got, expected))

    counts = Counter()
    rows = {name: q for name, _, q in cases()}
    need(len(rows) == 768 and len(PILOT) == 24 and PILOT <= rows.keys(), "scope")
    for args in settings():
        order, modes, split, delete, fixed, reader, token = args
        q = rows[key(*args)]
        need(len(q) == 43 and all(type(v) is bool for v in q.values()), args)
        counts["answers"] += len(q)
        for i in (0, 1):
            b = f"no_delivery_object_{i}_"
            chain = [q[b + "saved_entry_gain"] and q[b + "saved_entry_plain"],
                     q[b + "saved_same_initial"], q[b + "saved_entry_both_received"],
                     q[b + "sent_entry_both_received"]]
            need(chain == sorted(chain, reverse=True), args)
            for label, hit in zip(("individual", "initial", "saved", "sent"), chain, strict=True):
                counts[split + "_" + label] += hit
        if split == "0":
            continue
        atomic = rows[key(order, modes, "0", delete, fixed, reader, token)]
        need(not any(atomic[n] and not q[n] for n in q), ("lost", args))
        need(predict(*args, variant="empty") == atomic, ("empty", args))
        counts["pairs"] += 1
        if atomic != q:
            counts["changed"] += 1
            counts["different in " + order + "-" + modes + "-" + delete + fixed] += 1
            counts["changed_answers"] += sum(atomic[n] != q[n] for n in q)
            counts["changed_entry_GP"] += sum(
                atomic[n] != q[n] for n in q if n.endswith("_entry_both_received")
            )
    changes = alternatives()
    for name in ALTERNATIVES:
        counts["variant_" + name] = len(changes[name])
    for name, value in sorted(counts.items()):
        print(name, value)


if __name__ == "__main__":
    check()
