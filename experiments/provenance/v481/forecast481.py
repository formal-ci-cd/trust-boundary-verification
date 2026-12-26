"""Enumerate sender prefixes and ordered receipt outcomes without a solver."""

from collections import defaultdict
from functools import lru_cache

from inputs481 import TOTAL, at, index


@lru_cache(maxsize=6)
def sender_histories(order, fixed):
    finished = []

    def visit(pc, prefix):
        if all(c in "SFZ" for c in pc):
            finished.append((prefix, pc))
            return
        for i, phase in enumerate(pc):
            if phase not in "EU":
                continue
            if order != "I" and order.lower() != "ab"[i]:
                if pc[1 - i] in "EU":
                    continue
                if pc[1 - i] != "S":
                    visit(pc[:i] + "Z" + pc[i + 1:], prefix + ((i, "Z"),))
                    continue
            success = "U" if phase == "E" else "S"
            for result in (success if fixed == "1" else success + "F"):
                visit(pc[:i] + result + pc[i + 1:], prefix + ((i, result),))

    visit("EE", ())
    return tuple(finished)


def downloads(enabled, present, fixed):
    if not enabled:
        return ("skipped",)
    if not present:
        return ("failure",)
    return ("success",) if fixed == "1" else ("success", "failure")


@lru_cache(maxsize=None)
def receives(pc, fixed, gate, dep, names, allow):
    present = {job for job, state in zip("ab", pc, strict=True) if state == "S"}
    conclusion = "F" if "F" in pc else "S"
    histories = set()
    for first in downloads(gate in ("A", conclusion), names[0] in present, fixed):
        # A tolerated failure changes the job result but restores no artifact.
        result = "success" if first == "failure" and allow == "1" else first
        run = {"D": result == "success", "A": True, "F": result == "failure",
               "K": result == "skipped", "X": False}[dep]
        for second in downloads(run, names[1] in present, fixed):
            histories.add(frozenset(name for name, end in zip(names, (first, second), strict=True)
                                    if end == "success"))
    return frozenset(histories)


def predict(order, fixed, token, gate, dep, names, rights, allow):
    index(order, fixed, token, gate, dep, names, rights, allow)
    write_job = names[rights.index("w")]
    points = [(defaultdict(int), defaultdict(int)) for _ in "ab"]
    restored = write = gain = False
    for events, pc in sender_histories(order, fixed):
        for received in receives(pc, fixed, gate, dep, names, allow):
            restored |= bool(received)
            write |= write_job in received
            for t in ("01" if token == "u" else token):
                elevated = write_job in received and (write_job == "a" or t == "0")
                gain |= elevated
                for i, job in enumerate("ab"):
                    if pc[i] != "S":
                        continue
                    pos = events.index((i, "S")) + 1
                    label = 4 if job not in received else 1 if elevated and job == write_job else 2
                    points[i][0][t, events[:pos]] |= label
                    points[i][1][t, events] |= label
    bits = [restored, write, gain]
    for phases in points:
        common = []
        for groups in phases:
            per_token = defaultdict(int)
            for (t, _), endings in groups.items():
                per_token[t] |= endings
            common.append(any(v & 3 == 3 for v in per_token.values()))
            masks = set(groups.values())
            bits.extend(i in masks for i in range(8))
        bits.extend(common)
    return "".join("1" if b else "0" for b in bits)


def forecasts(start=0, stop=TOTAL):
    if not 0 <= start <= stop <= TOTAL:
        raise ValueError((start, stop))
    for i in range(start, stop):
        yield i, predict(*at(i))
