"""Finite sender graph and independent receiver outcomes. No SMV or verifier imports."""

import hashlib
import json
from collections import Counter
from functools import lru_cache
from itertools import product

from inputs464 import D, JOBS, PILOT, TOPOLOGY, encode, inputs, key, settings, sha


@lru_cache(maxsize=2)
def sender(shape, modes, split, delete, fixed):
    before, always, ancestors = TOPOLOGY[shape]
    parents = [set(JOBS.index(x) for x in before.get(j, "")) for j in JOBS]
    if ancestors:
        for via in range(3):
            for row in parents:
                if via in row:
                    row.update(parents[via])

    def moves(pc, owner, i):
        # E before echo, U ready to upload, C between deletion and creation.
        if pc[i] == "E":
            if any(pc[j] not in "SFZ" for j in parents[i]):
                return
            if JOBS[i] != always and any(pc[j] != "S" for j in parents[i]):
                yield "Z", owner
                return
            yield "U", owner
            if fixed == "0":
                yield "F", owner
            return
        if pc[i] not in "UC":
            return
        replacing = modes[i] == "R" and pc[i] == "U"
        slots = {owner}
        if replacing:
            slots = {None} if delete == "1" else {None, owner}
        for slot in slots:
            if replacing and split == "1":
                yield "C", slot
            elif slot is not None:
                yield "F", slot
            else:
                yield "S", i
                if fixed == "0":
                    yield "F", None

    saved = [set() for _ in JOBS]
    memo = {}

    def visit(pc, owner):
        state = pc, owner
        if state in memo:
            return memo[state]
        if all(s in "SFZ" for s in pc):
            return {(owner, "F" if "F" in pc else "S")}
        endings = set()
        for i in range(3):
            for step, slot in moves(pc, owner, i):
                child = pc[:i] + step + pc[i + 1:]
                suffix = visit(child, slot)
                if step == "S":
                    saved[i].add(frozenset(s if winner == i else "X" for winner, s in suffix))
                endings.update(suffix)
        if not endings:
            raise ValueError(("nonterminal dead end", state))
        memo[state] = endings
        return endings

    final = visit("EEE", None)
    return [(saved[i], {s for winner, s in final if winner == i}) for i in range(3)]


@lru_cache(maxsize=None)
def receiver(fixed, reader):
    choices = {"X": {frozenset()}}
    for status in "SF":
        jobs = []
        for guard, right in zip(reader[:2], reader[2:], strict=True):
            if guard not in ("A", status):
                jobs.append("-")
            else:
                jobs.append(right if fixed == "1" else right + "-")
        choices[status] = {frozenset(pair) - {"-"} for pair in product(*jobs)}
    return choices


def predict(shape, modes, split, delete, fixed, reader, token):
    graph = sender(shape, modes, split, delete, fixed)
    outcomes = receiver(fixed, reader)
    restored = write = gain = False
    entries = []
    for i, (saved, sent) in enumerate(graph):
        masks = [set(), set()]
        shared = [False, False]
        for permission in ("01" if token == "u" else token):
            writer = JOBS[i] == "b" and permission == "1"
            labels = {}
            for status, options in outcomes.items():
                labels[status] = 0
                for rights in options:
                    elevated = "w" in rights and not writer
                    labels[status] |= 4 if not rights else 1 if elevated else 2
                    if status in sent:
                        restored |= bool(rights)
                        write |= "w" in rights
                        gain |= elevated
            for phase, points in enumerate((saved, [(s,) for s in sent])):
                initial = 0
                for point in points:
                    mask = 0
                    for status in point:
                        mask |= labels[status]
                    masks[phase].add(mask)
                    initial |= mask
                shared[phase] |= (initial & 3) == 3
        entries.extend(n in group for group in masks for n in range(8))
        entries.extend(shared)
    return "".join("1" if b else "0" for b in (restored, write, gain, *entries))


def snapshot():
    return {key(*args): predict(*args) for args in settings()}


def register(data):
    sources, readers, pairs, triples = set(), set(), set(), set()
    hashes = {n: hashlib.sha256() for n in ("inputs", "all", "pilot", "rest")}
    for args in settings():
        k = key(*args)
        y = inputs(*args)
        files = {n: sha(v) for n, v in y.items()}
        sources.add(files["source.yml"])
        readers.add(files["reader.yml"])
        pairs.add((files["source.yml"], files["reader.yml"]))
        triples.add(sha(encode(files)))
        hashes["inputs"].update(encode([k, files, k in PILOT]))
        record = encode([k, data[k]])
        hashes["all"].update(record)
        hashes["pilot" if k in PILOT else "rest"].update(record)
    if not (len(data) == len(triples) == 29928 and len(PILOT) == 86 and PILOT <= data.keys()
            and all(len(bits) == 57 and set(bits) <= {"0", "1"} for bits in data.values())):
        raise ValueError("scope")
    return {
        "sha256": {n: h.hexdigest() for n, h in hashes.items()},
        "files": {n: sha((D / n).read_bytes()) for n in
                  ("plan.md", "inputs464.py", "forecast464.py")},
        "sources": len(sources), "readers": len(readers), "pairs": len(pairs),
        "inputs": len(triples), "profiles": len(set(data.values())),
        "counts": {stage: dict(Counter(b[:3] for k, b in data.items()
                                       if (k in PILOT) == (stage == "pilot")))
                   for stage in ("pilot", "rest")},
    }


if __name__ == "__main__":
    print(json.dumps(register(snapshot()), sort_keys=True, indent=2))
