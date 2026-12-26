"""Check fixed forecasts by enumerating schedules, including skipped and failed preparations."""

import json
from collections import Counter
from functools import lru_cache
from itertools import product

from design445 import D, PILOT, VARIANTS, encode, formulas, key, predict, settings, sha, snapshot
from check442 import schedules


def need(ok, issue):
    if not ok:
        raise ValueError(issue)


@lru_cache(maxsize=None)
def replay(order, modes, split, delete, fixed, variant):
    op = (True,) if fixed == "1" else (True, False)
    removal = (True,) if delete == "1" else (True, False)
    outcome = [set(), set()]
    eligible = [False, False]
    for schedule in schedules(order, modes, split):
        for a, b, c, d, e, f in product(op, op, op, op, removal, removal):
            seen = [0, 0]
            old = [None, None]
            failed, finished = set(), set()
            live = None
            for i in schedule:
                if i in finished or i in failed or (failed and order != "free"):
                    continue
                seen[i] += 1
                if seen[i] == 1:
                    if not (a, b)[i]:
                        failed.add(i)
                    continue
                if seen[i] == 2:
                    old[i] = live
                    if live == 1 - i:
                        eligible[i] = True
                    if modes[i] == "R":
                        if (e, f)[i]:
                            live = None
                        if split == "1" and not (variant == "empty" and old[i] is None):
                            continue
                if live is None and (c, d)[i]:
                    live = i
                    finished.add(i)
                    continue
                failed.add(i)
                if old[i] == 1 - i:
                    if variant == "rollback" and split == "0":
                        live = old[i]
                    outcome[i].add("loss" if live is None else "keep")
    hits = {f"no_j{i}_failure_{name}": name in outcome[i]
            for i, name in product(range(2), ("loss", "keep"))}
    return hits, eligible


def verify():
    raw = (D / "expected.json").read_bytes()
    need(sha(raw) == "090bab962f17ecfe36194d2160f959120daf2514e5ff7ee3cffb001c8b92049d"
         and raw == encode(snapshot()), "registration")
    prior = (D.parent / "v442" / "expected.json").read_bytes()
    need(sha(prior) == "b92998a9ffba0a4b1694ddaa727c1bbf6edd98f8de4f6239075f4f25ff84f116",
         "inputs")
    frozen, original = json.loads(raw), json.loads(prior)
    need(frozen.keys() == original.keys() and len(PILOT) == 24 and PILOT <= frozen.keys(),
         "inventory")
    counts, delta = Counter(), Counter()
    for args in settings():
        k = key(*args)
        need(frozen[k]["inputs"] == sha(encode(original[k][0])), k)
        questions = formulas(*args)
        for i, mode in enumerate(args[1]):
            for name in ("loss", "keep"):
                formula = questions[f"no_j{i}_failure_{name}"]
                split = args[2] == "1" and mode == "R"
                need(formula.count("EX ") == 1 + split
                     and formula.count(f"artifact_pending_j{i}_s1") == 2 * split, k)
        for variant in VARIANTS:
            actual, eligible = replay(*args[:5], variant)
            need(questions.keys() == actual.keys() and actual == predict(*args, variant=variant),
                 (k, variant))
            for i, mode in enumerate(args[1]):
                labels = [t for t in ("loss", "keep") if actual[f"no_j{i}_failure_{t}"]]
                category = "+".join(labels) or ("no failure" if eligible[i] else "no prior")
                counts[variant, mode, category] += 1
            if variant != "main":
                main = frozen[k]["answers"]["main"]
                delta[variant, "settings"] += main != actual
                delta[variant, "directions"] += sum(
                    any(actual[n] != main[n] for n in actual if n.startswith(f"no_j{i}_"))
                    for i in range(2)
                )
                delta[variant, "answers"] += sum(actual[n] != main[n] for n in actual)
    for record, value in sorted(counts.items()):
        print(*record, value)
    for record, value in sorted(delta.items()):
        print("different", *record, value)


if __name__ == "__main__":
    verify()
