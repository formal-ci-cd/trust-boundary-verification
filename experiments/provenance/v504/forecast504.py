"""Four senders. Enumerate prefixes with anonymous inventory, classify suffixes algebraically."""

import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v468"))
import inputs468

JOBS = (1, 2, 4, 8)
ALL = sum(JOBS)
BD = 2 | 8
G, P, M = 1, 2, 4


def endings(parents, replace, tolerate, free, done, passed, ready, waiting):
    """Return (keep and succeed, keep and fail, lose the just-created object)."""
    unfinished = ALL ^ done
    # Keeping this generation forces every subsequent upload to collide.
    keep_success = done == passed and not (unfinished & ~tolerate)
    keep_failure = not keep_success or (free and bool(unfinished & ~ready))

    # Before the first effective deletion the only newly successful predecessors
    # can be jobs that are allowed to collide. Compute that closure.
    possible = passed
    while True:
        before = possible
        for job, required in zip(JOBS, parents):
            if job & (done | possible) or required & ~possible:
                continue
            if job & replace & ~waiting:
                return keep_success, keep_failure, True
            if job & tolerate:
                possible |= job
        if before == possible:
            return keep_success, keep_failure, False


@lru_cache(maxsize=2)
def entries(dag, modes, split, fixed, allow):
    """Only prefixes need state exploration. Keep no owner or suffix graph."""
    parents = tuple(sum(1 << p for p in row) for row in inputs468.PARENTS[dag])
    replace = sum(j for j, mode in zip(JOBS, modes) if mode == "R")
    separate = replace if split == "1" else 0
    tolerate = BD if allow == "1" else 0
    free = fixed == "0"
    # Four job sets plus existence of any report. A prepared job remains ready
    # through its deletion. A failed or blocked predecessor cannot enable a job.
    todo = [(0, 0, 0, 0, False)]
    seen = set()
    found = set()
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        done, passed, ready, waiting, occupied = state
        for i, job in enumerate(JOBS):
            if job & done or parents[i] & ~passed:
                continue
            if not job & ready:
                todo.append((done, passed, ready | job, waiting, occupied))
                if free:  # echo failure is never tolerated
                    todo.append((done | job, passed, ready, waiting, occupied))
                continue
            if job & separate & ~waiting:
                todo.append((done, passed, ready, waiting | job, False))
                if occupied:
                    todo.append((done, passed, ready, waiting | job, True))
                continue

            # An atomic overwrite can delete here. A split creator never retries deletion.
            atomic = job & replace & ~separate
            closed = done | job
            prepared = ready ^ job
            pending = waiting & ~job
            if not occupied or atomic:
                post = (closed, passed | job, prepared, pending)
                found.add((i, pending.bit_count(), *endings(parents, replace, tolerate, free, *post)))
                todo.append((*post, True))
            failed = (closed, passed | (job & tolerate), prepared, pending)
            if occupied:  # collision, with no deletion on this transition
                todo.append((*failed, True))
            if free and (not occupied or atomic):  # creation failed in an empty slot
                todo.append((*failed, False))
    return frozenset(found)


def predict(dag, modes, split, fixed, allow, reader):
    """Return 128 bits ordered by generation, exact ending mask, pending count."""
    inputs468.index(dag, modes, split, fixed, allow, reader)
    bits = ["0"] * 128
    free = fixed == "0"
    for i, count, success, failure, lost in entries(dag, modes, split, fixed, allow):
        # Each initial token choice gets its own exact mask. Do not pool the choices.
        for can_write in ((False, True) if JOBS[i] & BD else (False,)):
            mask = M if free or lost else 0
            if success:
                mask |= P
            if failure:
                mask |= P if can_write else G
                if free and reader == "AFrw":
                    mask |= P
            if not mask:
                raise ValueError("saved generation with no possible completion")
            bits[32 * i + 4 * mask + count] = "1"
    return "".join(bits)


def forecasts(start=0, stop=inputs468.TOTAL):
    for i, args in enumerate(inputs468.settings(start, stop), start):
        yield i, predict(*args)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: forecast504.py START STOP")
    for i, value in forecasts(int(sys.argv[1]), int(sys.argv[2])):
        print(i, value)
