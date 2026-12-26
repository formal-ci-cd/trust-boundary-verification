"""Generate predictions on demand from local event rules, independently of SMV."""

from functools import lru_cache
from itertools import product

from inputs468 import JOBS, PARENTS, TOTAL, index, settings

LABELS = ("empty", "G", "P", "GP", "M", "GM", "PM", "GPM")


@lru_cache(maxsize=2)
def sender(dag, modes, split, fixed, allow):
    parents = PARENTS[dag]
    saved = [set() for _ in JOBS]
    memo = {}

    def actions(pc, owner, i):
        # E before echo, U before upload, C after delete, D/F/Z done/failed/skipped.
        if pc[i] == "E":
            if any(pc[p] in "EUC" for p in parents[i]):
                return
            if any(pc[p] != "D" for p in parents[i]):
                yield "Z", owner
                return
            yield "U", owner
            if fixed == "0":
                yield "F", owner
            return
        if pc[i] not in "UC":
            return
        failure = "D" if allow == "1" and JOBS[i] in "bd" else "F"
        replacing = pc[i] == "U" and modes[i] == "R"
        for slot in ({owner, None} if replacing else {owner}):
            if replacing and split == "1":
                yield "C", slot
            elif slot is not None:
                yield failure, slot
            else:
                yield "D", i
                if fixed == "0":
                    yield failure, None

    def visit(pc, owner):
        state = pc, owner
        if state in memo:
            return memo[state]
        if all(stage in "DFZ" for stage in pc):
            return {(owner, "F" if "F" in pc else "S")}
        ends = set()
        for i in range(4):
            for stage, live in actions(pc, owner, i):
                options = visit(pc[:i] + stage + pc[i + 1:], live)
                # A tolerated upload failure can finish a job without creating its object.
                if stage == "D" and live == i:
                    saved[i].add(frozenset(s if final == i else "X" for final, s in options))
                ends.update(options)
        if not ends:
            raise ValueError(("no completion", state))
        memo[state] = ends
        return ends

    final = visit("EEEE", None)
    memo.clear()
    return tuple((frozenset(saved[i]), frozenset(s for j, s in final if j == i))
                 for i in range(4))


@lru_cache(maxsize=4)
def receipts(fixed, reader):
    choices = {"X": {frozenset()}}
    for status in ("S", "F"):
        jobs = []
        for guard, right in zip(reader[:2], reader[2:], strict=True):
            if guard not in ("A", status):
                jobs.append("-")
            else:
                jobs.append(right if fixed == "1" else right + "-")
        choices[status] = {frozenset(pair) - {"-"} for pair in product(*jobs)}
    return choices


def predict(dag, modes, split, fixed, allow, reader):
    index(dag, modes, split, fixed, allow, reader)
    outcomes = receipts(fixed, reader)
    restored = write = gain = False
    generations = []
    for job, (saved, sent) in zip(JOBS, sender(dag, modes, split, fixed, allow), strict=True):
        masks, shared = [set(), set()], [False, False]
        for writer in ((False, True) if job in "bd" else (False,)):
            classes = {}
            for status, possibilities in outcomes.items():
                classes[status] = 0
                for rights in possibilities:
                    elevated = "w" in rights and not writer
                    classes[status] |= 4 if not rights else 1 if elevated else 2
                    if status in sent:
                        restored |= bool(rights)
                        write |= "w" in rights
                        gain |= elevated
            for phase, points in enumerate((saved, [(s,) for s in sent])):
                initial = 0
                for point in points:
                    available = 0
                    for outcome in point:
                        available |= classes[outcome]
                    masks[phase].add(available)
                    initial |= available
                shared[phase] |= (initial & 3) == 3
        generations.extend(m in group for group in masks for m in range(8))
        generations.extend(shared)
    return "".join("1" if x else "0" for x in (restored, write, gain, *generations))


def forecasts(start=0, stop=TOTAL):
    for i, args in enumerate(settings(start, stop), start):
        yield i, predict(*args)


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        sys.exit("usage: forecast468.py START STOP   (0-based, STOP excluded)")
    for i, bits in forecasts(int(sys.argv[1]), int(sys.argv[2])):
        print(i, bits)
