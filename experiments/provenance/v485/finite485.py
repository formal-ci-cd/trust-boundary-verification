"""Finite interleaving systems only. No workflow generation or solver calls."""

import json
import sys
from collections import Counter
from itertools import permutations, product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v335"))
from finite335 import closure, defects, need, reverse


def dags(n):
    arcs = list(permutations(range(n), 2))
    for selected in product((False, True), repeat=len(arcs)):
        pred = [set() for _ in range(n)]
        for (u, v), yes in zip(arcs, selected, strict=True):
            if yes:
                pred[v].add(u)
        done = set()
        while choices := {j for j in range(n) if j not in done and pred[j] <= done}:
            done.update(choices)
        if len(done) == n:
            yield pred


def explore(initial, successors, label):
    todo = list(initial)
    graph = {}
    while todo:
        s = todo.pop()
        if s not in graph:
            graph[s] = {s, *successors(s)}
            todo.extend(graph[s])
    return graph, set(initial), {s: label(s) for s in graph}


def helpers(pred, fixed=False, post=False):
    # A failed operation ends the job immediately. post adds a negative control.
    def moves(s):
        for j, stage in enumerate(s):
            if stage == "w":
                if any(s[p] not in "SFZ" for p in pred[j]):
                    continue
                targets = "e" if all(s[p] == "S" for p in pred[j]) else "Z"
            elif stage in "eu":
                success = "u" if stage == "e" else "p" if post else "S"
                targets = success if fixed else success + "F"
            elif stage == "p":
                targets = "S"
            else:
                continue
            for nxt in targets:
                yield s[:j] + nxt + s[j + 1:]

    return explore({"w" * len(pred)}, moves, visible)


def visible(s):
    if any(x not in "SFZ" for x in s):
        return "busy"
    return "failure" if "F" in s else "success"


def block(s, fixed):
    if visible(s) != "busy":
        return visible(s)
    if fixed:
        return "open"
    if "F" in s:
        return "failed_open"
    return "one" if s.count("S") == len(s) - 1 else "many"


def quotient(n, fixed):
    exits = {
        "many": {"one", "failed_open"},
        "one": {"success", "failure"},
        "failed_open": {"failure"},
        "open": {"success"},
        "success": set(), "failure": set(),
    }
    root = "open" if fixed else "one" if n == 1 else "many"
    return explore({root}, exits.get, lambda x: "busy" if exits[x] else x)


def chain(n, fixed):
    return helpers([set()] + [{i - 1} for i in range(1, n)], fixed)


def compose(aux, gate, vary, token):
    """A retained report, an optional last operation and a single retrieval attempt."""
    graph, start, status = aux

    def moves(state):
        main, s, t = state
        for other in graph[s] - {s}:
            yield main, other, t
        busy = status[s] == "busy"
        if main == "ready":
            take = gate == "any" or gate == status[s]
            yield ("saved" if take else "absent"), s, t
        elif main == "saved":
            for target in (("ok", "bad", "lost") if vary else ("ok",)):
                yield target, s, t
        elif main in ("ok", "bad", "lost", "absent") and not busy:
            if main in ("lost", "absent") or vary:
                yield "M", s, t
            if main in ("ok", "bad"):
                if main == "bad" or status[s] == "failure":
                    yield ("W" if t else "G"), s, t
                else:
                    yield "P", s, t

    def label(state):
        main, s, t = state
        atoms = {"writer"} if t else set()
        if main in ("saved", "ok", "bad"):
            atoms.add("saved")
            if main != "saved" and status[s] != "busy":
                atoms.add("sent")
        if main in ("G", "P", "W", "M"):
            atoms.update(("end", "P" if main == "W" else main))
            if main != "M":
                atoms.add("received")
            if main in ("W", "G"):
                atoms.add("write")
        return atoms

    tokens = (False, True) if token == "both" else (False,)
    return explore({("ready", s, t) for s in start for t in tokens}, moves, label)


def observe(system):
    # All graph states were reached by explore. Compute EF by backward closure.
    graph, roots, labels = system
    back = reverse(graph)

    def states(atom):
        return {s for s in graph if atom in labels[s]}

    reachable = {k: closure(back, states(k)) for k in ("G", "P", "M", "end")}
    result = {k: bool(states(k)) for k in ("received", "write", "G")}
    for phase in ("saved", "sent"):
        at = states(phase)
        entries = {v for u in graph.keys() - at for v in graph[u] if v in at}
        result[phase] = bool(at)
        result[phase + "_initial"] = bool(
            roots & closure(back, at & reachable["G"]) & closure(back, at & reachable["P"])
        )
        result[phase + "_stuck"] = bool(entries - reachable["end"])
        for subset in ("G", "P", "M", "GP", "GM", "PM", "GPM"):
            result[phase + "_has_" + subset] = any(
                all(v in reachable[k] for k in subset) for v in entries
            )
            if subset != "GPM":
                result[phase + "_only_" + subset] = any(
                    all((v in reachable[k]) == (k in subset) for k in "GPM")
                    for v in entries
                )
    need(len(result) == 35, "observation count")
    return result


def negative():
    def observations(aux, gate="busy"):
        return observe(compose(aux, gate, False, "off"))

    two = chain(2, False)
    single = chain(1, False)
    delayed = helpers([set(), {0}], post=True)
    fixed = chain(1, True)
    committed = explore({"x", "y"}, lambda s: {"x": {"success"}, "y": {"failure"}}.get(s, set()),
                        lambda s: "busy" if s in ("x", "y") else s)

    def change(left, right, name):
        need(left[name] and not right[name], name)
        return sorted(k for k in left if left[k] != right[k])

    actual = observations(two)
    normal = observations(single)
    # Starting the main job only when the helpers are still busy is observable here.
    results = {
        "two_to_one": change(actual, normal, "saved_only_G"),
        "post": change(observations(delayed), actual, "saved_only_P"),
        "fixed": change(observations(two, "any"), observations(fixed, "any"), "G"),
        "committed": change(normal, observations(committed), "saved_initial"),
    }
    for aux in (delayed, committed):
        mapping = ({s: block(s, False) for s in aux[0]} if aux is delayed else
                   {s: "one" if s in ("x", "y") else s for s in aux[0]})
        need("exit" in defects(aux, quotient(2 if aux is delayed else 1, False), mapping),
             "exit not rejected")
    # Arbitrary EX is sensitive to the number of local steps before completion.
    q = quotient(1, False)
    need("success" in q[0]["one"] and "S" not in single[0]["w"], "EX")
    results["EX_success_from_start"] = {"one_real_helper": False, "one_block": True}
    return results


def check():
    totals = Counter()
    for n, expected in enumerate((1, 3, 25, 543), 1):
        graphs = list(dags(n))
        need(len(graphs) == expected, ("DAG count", n))
        totals["DAGs"] += len(graphs)
        for fixed in (False, True):
            small = quotient(n, fixed)
            rep = chain(1 if fixed else min(n, 2), fixed)
            need(not defects(rep, small, {s: block(s, fixed) for s in rep[0]}), "representative")
            for pred in graphs:
                aux = helpers(pred, fixed)
                h = {s: block(s, fixed) for s in aux[0]}
                need(not defects(aux, small, h), (pred, fixed))
                totals.update(aux_systems=1, aux_states=len(aux[0]))
                if n > 3:
                    continue
                for cfg in product(("any", "busy", "success", "failure"), (False, True), ("off", "both")):
                    full = compose(aux, *cfg)
                    reduced = compose(small, *cfg)
                    mapping = {(m, a, t): (m, h[a], t) for m, a, t in full[0]}
                    need(not defects(full, reduced, mapping), ("compose", pred, cfg))
                    answers = observe(full)
                    need(answers == observe(reduced) == observe(compose(rep, *cfg)),
                         ("answers", pred, cfg))
                    totals.update(products=1, product_states=len(full[0]), questions=len(answers))
                    totals["positive"] += sum(answers.values())
    return {"totals": dict(totals), "controls": negative()}


if __name__ == "__main__":
    print(json.dumps(check(), indent=2, sort_keys=True))
