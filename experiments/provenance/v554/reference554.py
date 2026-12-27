"""Finite interleaving semantics for the literal control families, without reading compiler output."""

from collections import deque
from itertools import product
from typing import NamedTuple

# Echo -> a nonempty text. Upload sites are in written order within each producer.
PROGRAM = {
    "once": ("write", "create"),
    "omitted": ("write", "omit"),
    "empty": ("write", "warn"),
    "warn": ("write", "create", "write", "empty_replace"),
    "replace": ("write", "create", "write", "replace"),
    "conflict": ("write", "create", "write", "create"),
    "tolerate": ("write", "create", "write", "tolerate"),
    "post": ("write", "error", "always_create"),
    "parallel": ("write", "replace"),
}


class Case(NamedTuple):
    mode: str
    gate: str
    execute: bool
    allowed: bool
    write: bool
    fork: bool
    force_delete: bool

    def name(self):
        return "-".join((self.mode, self.gate, "".join(str(int(b)) for b in self[2:])))

    def jobs(self):
        if self.mode == "parallel":
            return (PROGRAM[self.mode],) * 2 + (("fetch", "read"),)
        return (PROGRAM[self.mode], ("fetch",))

    def sites(self):
        return [
            (j, s)
            for j, cmds in enumerate(self.jobs()[:-1])
            for s, cmd in enumerate(cmds)
            if cmd != "write"
        ]


def cohort():
    for mode in PROGRAM:
        if mode == "parallel":
            for args in product((False, True), repeat=3):
                yield Case(mode, "success", True, True, *args)
        else:
            for gate, *bits in product(
                ("success", "failure", "either"), *((False, True),) * 4
            ):
                yield Case(mode, gate, *bits, True)
                if mode == "replace":
                    yield Case(mode, gate, *bits, False)


class Job(NamedTuple):
    phase: str = "waiting"
    outcomes: tuple = ()

    def failed(self):
        return "failure" in self.outcomes


class State(NamedTuple):
    jobs: tuple
    live: int = -1
    taken: int = -1

    def terminal(self):
        return self.jobs[-1].phase in ("done", "failed", "skipped")


def advance(c, state):
    yield state
    programs = c.jobs()
    for j, (job, code) in enumerate(zip(state.jobs, programs, strict=True)):

        def move(new, live=state.live, taken=state.taken, *, j=j):
            return State(state.jobs[:j] + (new,) + state.jobs[j + 1 :], live, taken)

        if job.phase == "waiting":
            if j == len(programs) - 1:
                parents = state.jobs[:-1]
                if not all(x.phase in ("done", "failed") for x in parents):
                    continue
                prior = (
                    "failure"
                    if any(x.phase == "failed" for x in parents)
                    else "success"
                )
                if c.gate not in ("either", prior):
                    yield move(Job("skipped"))
                    continue
            yield move(Job("running"))
            continue
        if job.phase not in ("running", "creating"):
            continue
        s = len(job.outcomes)
        cmd = code[s]
        status = "success"
        live, taken = state.live, state.taken
        if (
            (job.failed() and cmd != "always_create")
            or cmd == "omit"
            or (cmd == "fetch" and not c.execute)
        ):
            status = "skipped"
        elif cmd == "error":
            status = "failure"
        elif cmd == "replace" and job.phase != "creating":
            # A separate creation step permits a rival to publish in between.
            yield move(Job("creating", job.outcomes), live=-1)
            if live != -1 and not c.force_delete:
                yield move(Job("creating", job.outcomes))
            continue
        elif cmd in ("create", "always_create", "tolerate", "replace"):
            if live == -1:
                live = c.sites().index((j, s))
            else:
                status = "tolerated" if cmd == "tolerate" else "failure"
        elif cmd == "fetch":
            if live == -1 or not c.allowed:
                status = "failure"
            else:
                taken = live
        elif cmd not in ("write", "read", "empty_replace", "warn"):
            raise ValueError(cmd)
        new = Job("running", job.outcomes + (status,))
        if len(new.outcomes) == len(code):
            new = new._replace(phase="failed" if new.failed() else "done")
        yield move(new, live, taken)


def graph(c):
    root = State((Job(),) * len(c.jobs()))
    states = [root]
    links = []
    ids = {root: 0}
    pending = deque([root])
    while pending:
        edges = set()
        for s in advance(c, pending.popleft()):
            if s not in ids:
                ids[s] = len(states)
                states.append(s)
                pending.append(s)
            edges.add(ids[s])
        links.append(sorted(edges))
    if not any(s.terminal() for s in states):
        raise ValueError("no completion")
    return states, links
