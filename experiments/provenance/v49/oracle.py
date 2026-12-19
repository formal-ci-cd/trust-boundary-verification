"""Finite reference on two partially ordered command sequences; no SMV/IR or parser imports."""

from collections import deque
from typing import NamedTuple


class Case(NamedTuple):
    cache: bool
    save: bool
    receive: bool
    read: bool
    pr: bool
    write: bool
    replace: bool
    needs: bool
    indirect: bool
    fail: bool


class State(NamedTuple):
    producer: int = 0
    consumer: int = 0
    shared: bool = False
    attempted: bool = False
    received: bool = False
    origin: bool = False
    used: bool = False


def advance(s, c, allow):
    if s.producer == 0:
        yield "generate", s._replace(producer=1)
    elif s.producer == 1:
        yield "upload" if c.save else "skip-save", s._replace(producer=2, shared=c.save)
    if c.needs and s.producer != 2:
        return
    if s.consumer == 0:
        if not c.receive:
            yield "skip-get", s._replace(consumer=1)
        elif s.shared:
            yield (
                "get",
                s._replace(consumer=1, attempted=True, received=True, origin=True),
            )
        else:
            yield "miss", s._replace(consumer=1 if c.cache else -1, attempted=True)
    elif s.consumer == 1:
        yield (
            "replace" if c.replace else "other",
            s._replace(consumer=2, origin=s.origin and not c.replace),
        )
    elif s.consumer == 2:
        if not c.indirect:
            yield "direct", s._replace(consumer=3)
        else:
            yield "independent", s._replace(consumer=3, origin=False)
            if s.origin and allow:
                yield "derived", s._replace(consumer=3, origin=True)
    elif s.consumer == 3:
        # Missing local content may change termination, not any of the tagged observations.
        if not c.read:
            yield "skip-read", s._replace(consumer=4)
        else:
            yield (
                "read-then-fail" if c.fail else "read",
                s._replace(consumer=-1 if c.fail else 4, used=s.origin),
            )


def observations(s, c):
    dirty = s.received and c.pr
    use = s.used and c.pr
    l2 = use and c.write
    return dict(
        initial=True,
        prepared=s.producer == 1,
        saved=s.shared,
        attempted=s.attempted,
        early=s.attempted and s.producer == 1 and not s.shared,
        receipt=s.received,
        untrusted=dirty,
        privileged_receipt=dirty and c.write,
        origin_use=use,
        l2=l2,
        l2_done=l2 and s.consumer == 4,
        l2_failed=l2 and s.consumer == -1,
    )


def explore(c, allow):
    start = State()
    paths = {start: []}
    pending = deque([start])
    first = {}
    while pending:
        s = pending.popleft()
        for name, hit in observations(s, c).items():
            if hit:
                first.setdefault(name, paths[s])
        for step, t in advance(s, c, allow):
            if t not in paths:
                paths[t] = paths[s] + [step]
                pending.append(t)
    return dict(
        states=len(paths),
        answers={
            k: "reach" if k in first else "unreachable" for k in observations(start, c)
        },
        examples=first,
    )
