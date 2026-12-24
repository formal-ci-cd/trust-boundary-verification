"""Finite, inert two-upload sender. No YAML, action execution, solver or network."""

import json
from collections import deque
from itertools import product
from pathlib import Path
from typing import NamedTuple

STEPS = "AB"
PLANS = {
    "ordered": ("A", "wA", "B", "wB"),
    "foreground": ("A", "B", "wB", "wA"),
    "group": ("A", "B", "wAB"),
    "first": ("A", "B", "wA"),
    "implicit": ("A", "B"),
}


class State(NamedTuple):
    pc: int = 0
    phases: str = "--"  # R running, D decided, F finished, J joined, S skipped
    reserved: str = ""

    def at(self, statuses):
        return "".join(
            s for s, p in zip(STEPS, self.phases, strict=True) if p in statuses
        )

    def successful(self, statuses):
        return "".join(s for s in self.at(statuses) if s in self.reserved)

    def failed(self):
        return any(s not in self.reserved for s in self.at("J"))

    def update(self, targets, phase, *, advance=False, won=False):
        return State(
            self.pc + int(advance),
            "".join(
                phase if s in targets else p
                for s, p in zip(STEPS, self.phases, strict=True)
            ),
            "".join(sorted(self.reserved + (targets if won else ""))),
        )


def need(ok, message):
    if not ok:
        raise ValueError(message)


def transitions(s, plan, same, fail, cutoff):
    if s.pc < len(plan):
        token = plan[s.pc]
        if token in STEPS:
            skip = s.failed()
            yield (
                ("skip " if skip else "start ") + token,
                s.update(token, "S" if skip else "R", advance=True),
            )
        else:
            targets = token[1:]
            if all(t in s.at("FS") for t in targets):
                ready = "".join(t for t in targets if t in s.at("F"))
                yield "wait " + targets, s.update(ready, "J", advance=True)
    elif not cutoff and not s.at("RD"):
        yield "end", s.update(s.at("F"), "J", advance=True)
    for t in s.at("R"):
        won = t not in fail and not (same and s.reserved)
        yield ("claim " if won else "fail ") + t, s.update(t, "D", won=won)
    for t in s.at("D"):
        yield "finish " + t, s.update(t, "F")


def explore(plan, same, fail, *, cutoff=False):
    start = State()
    paths = {start: []}
    queue = deque([start])
    ends = {}
    while queue:
        s = queue.popleft()
        if s.pc > len(plan):
            need(not s.at("RDF-"), "unfinished job")
            label = (s.successful("J") or "-") + (
                "/failure" if s.failed() else "/success"
            )
            ends.setdefault(label, paths[s])
            continue
        edges = list(transitions(s, plan, same, fail, cutoff))
        need(edges or (cutoff and s.pc == len(plan)), "dead end")
        for event, nxt in edges:
            need(not same or len(nxt.reserved) <= 1, "collision")
            if nxt not in paths:
                paths[nxt] = [*paths[s], event]
                queue.append(nxt)
    return paths, ends


def expected(mode, same, fail):
    if "A" in fail:
        return {"-/failure" if mode == "ordered" or "B" in fail else "B/failure"}
    if "B" in fail:
        return {"A/failure"}
    if not same:
        return {"AB/success"}
    return {"A/failure"} if mode == "ordered" else {"A/failure", "B/failure"}


def witness(paths, test):
    return next((p for s, p in paths.items() if test(s)), None)


def extend(paths, state, events, plan, fail):
    trace = paths[state].copy()
    for label in events:
        edges = dict(transitions(state, plan, False, fail, False))
        need(label in edges and edges[label] in paths, label)
        state = edges[label]
        trace.append(label)
    return state, trace


def results():
    rows = {}
    examples = {}
    for same, fail in product((False, True), ("", "A", "B", "AB")):
        baseline = expected("ordered", same, fail)
        for mode, plan in PLANS.items():
            paths, ends = explore(plan, same, fail)
            key = f"{mode}-{'same' if same else 'distinct'}-{fail or 'none'}"
            need(set(ends) == expected(mode, same, fail), key)
            rows[key] = {
                "states": len(paths),
                "outcomes": sorted(ends),
                "lost_if_ordered": sorted(set(ends) - baseline),
                "added_if_ordered": sorted(baseline - set(ends)),
            }
            if not same and not fail:
                only_b = witness(paths, lambda s: s.successful("FJ") == "B")
                need((only_b is None) == (mode == "ordered"), key)
                if mode == "first":
                    s, trace = extend(
                        paths, State(2, "FF", "AB"), ["wait A"], plan, fail
                    )
                    need(
                        s.successful("FJ") == "AB" and s.successful("J") == "A",
                        "joined only A",
                    )
                    examples["only_A_published"] = trace
                if mode == "group":
                    examples["only_B_finished"] = only_b
            if same and not fail and mode == "group":
                examples["either_reservation"] = ends
            if not same and fail == "A" and mode == "foreground":
                s, trace = extend(
                    paths,
                    State(1, "F-"),
                    ["start B", "claim B", "finish B", "wait B"],
                    plan,
                    fail,
                )
                need(not s.failed() and s.successful("J") == "B", "deferred failure")
                examples["deferred_failure"] = trace
    paths, ends = explore(("A",), False, "", cutoff=True)
    prefixes = {s.phases[0]: p for s, p in paths.items() if s.pc == 1}
    need(not ends and set(prefixes) == set("RDF"), "cancel prefix")
    lost = sum(bool(r["lost_if_ordered"]) for r in rows.values())
    added = sum(bool(r["added_if_ordered"]) for r in rows.values())
    need((len(rows), lost, added) == (40, 12, 8), "outcomes")
    return {
        "settings": len(rows),
        "lost": lost,
        "added": added,
        "rows": rows,
        "examples": examples,
        "before_cancel": prefixes,
    }


if __name__ == "__main__":
    obj = results()
    need(
        obj == json.loads(Path(__file__).with_name("summary.json").read_bytes()),
        "stored summary",
    )
    print({k: obj[k] for k in ("settings", "lost", "added")})
