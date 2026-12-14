"""A two-cell file store. No compiler or SMV implementation is called by the oracle."""
import hashlib
import itertools
import json
from pathlib import Path
import sys
from controls import inputs as fixture

FILES = ("report.txt", "utility.js")
OPS = ("put0","put1","ifempty0","ifempty1","copy0","copy1",
       "remove0","remove1","force0","force1","ok","fail")


def step(sequence, extra):
    # None = absent, 0 = local, 1 = copied from shared, 2 = the downloaded member.
    store = [2, 2 if extra else None]
    for op in sequence:
        if op in ("ok","fail"):
            return op == "ok", store
        i = int(op[-1])
        action = op[:-1]
        if action == "put":
            store[i] = 0
        elif action == "ifempty":
            if store[i] is None:
                store[i] = 0
        elif action == "copy":
            if store[1-i] is None:
                return False, store
            store[i] = int(store[1-i] > 0)
        elif action in ("remove","force"):
            if action == "remove" and store[i] is None:
                return False, store
            store[i] = None
        else:
            raise ValueError(op)
    return True, store


def expected(seq):
    answers = {}
    for extra in (False, True):
        ok, store = step(seq, extra)
        prefix = "q_" + str(int(extra))
        answers[prefix+"_success"] = ok
        answers[prefix+"_failure"] = not ok
        for i, cell in enumerate(store):
            name = prefix+"_"+str(i)
            answers[name+"_exists"] = cell is not None
            answers[name+"_shared"] = cell in (1,2)
            answers[name+"_direct"] = cell == 2
            answers[name+"_use"] = cell == 2
    return answers


def line(op):
    if op == "fail":
        return "exit 1"
    if op == "ok":
        return "exit 0"
    i = int(op[-1])
    path = FILES[i]
    return dict(put=f"echo local > {path}", ifempty=f"test -f {path} || echo 'new' > {path}",
                copy=f"cp {FILES[1-i]} {path}", remove=f"rm {path}", force=f"rm -f {path}")[op[:-1]]


def inputs(seq):
    data = fixture(("review-fork","live","contents: write, actions: read",False,True,"root","keep"))
    block = "\n          ".join(line(s) for s in seq)
    data["second.yml"] = data["second.yml"].replace("run: echo ready","run: |\n          "+block).replace(
        "actions/github-script@v9", "actions/github-script@v9\n        if: ${{ !cancelled() }}")
    return data


def plan():
    return [dict(index=i, sequence=list(seq), expected=expected(seq),
                 inputs={k:hashlib.sha256(v.encode()).hexdigest() for k,v in inputs(seq).items()})
            for i, seq in enumerate(itertools.product(OPS, repeat=3))]


if __name__ == "__main__":
    with Path(sys.argv[1]).open("x") as out:
        json.dump(plan(), out, sort_keys=True)
