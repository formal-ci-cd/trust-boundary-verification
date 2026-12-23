"""Construct a tiny labelled graph directly; answer queries by backward reachability."""

import json
from collections import Counter, defaultdict, deque
from itertools import permutations
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def require(check, label):
    if not check:
        raise ValueError(label)


def decode(code, n):
    edges = list(permutations(range(n), 2))
    return tuple(
        frozenset(i for bit, (i, d) in enumerate(edges) if d == j and code & (1 << bit))
        for j in range(n)
    )


def graph(kinds, deps, split):
    # 0 waiting, 1 pending creation after deletion, 2 success, 3 failure, 4 skipped
    root = ((0,) * len(kinds), -1)
    q = deque([root])
    reached = {root}
    pred = defaultdict(set)
    edges = 0
    labels = {}
    while q:
        node = q.popleft()
        phase, live = node
        children = set()
        for job in range(len(kinds)):
            if phase[job] >= 2:
                continue
            parents = {phase[p] for p in deps[job]}
            if parents.intersection({0, 1}):
                continue
            overwrite = kinds[job] in (3, 4)
            tolerate = kinds[job] in (2, 4)

            def child(result, owner, j=job, phase=phase, children=children):
                children.add((phase[:j] + (result,) + phase[j + 1 :], owner))

            if parents - {2}:
                child(4, live)
            elif overwrite and not phase[job] and split:
                child(1, -1)
                child(1, live)
            else:
                if live < 0 or (overwrite and not split):
                    child(2, job)
                if live >= 0:
                    child(2 if tolerate else 3, live)
        if not children:
            require(min(phase) >= 2 and live >= 0, "unlabelled deadlock")
            labels[node] = (live, 3 in phase)
        edges += len(children)
        for dst in children:
            pred[dst].add(node)
            if dst not in reached:
                reached.add(dst)
                q.append(dst)

    def pre(seeds):
        visited = set(seeds)
        todo = list(visited)
        while todo:
            for state in pred[todo.pop()]:
                if state not in visited:
                    visited.add(state)
                    todo.append(state)
        return visited

    require(pre(labels) == reached, "no completion")
    result = []
    ends = set(labels)
    for failed in (False, True):
        any_receipt = pre(s for s, t in labels.items() if t[1] == failed)
        for writer in range(len(kinds)):
            c = {s for s in reached if s[1] == writer}
            d = c & ends
            ok = {s for s, t in labels.items() if t == (writer, failed)}
            y = pre(ok)
            z = pre(ends - ok)

            def stages(points, y=y, z=z):
                return [
                    bool(points),
                    bool(points & y),
                    bool(points & z),
                    bool(points & y & z),
                    False,
                ]

            yes = bool(ok)
            result.append(
                (
                    2 * writer + int(failed),
                    [True, bool(c and any_receipt), bool(c & any_receipt), yes],
                    [bool(c), yes, yes and failed, *stages(c), *stages(d)],
                )
            )
    return sorted(result), len(reached), edges


def compare(key, computed, answers, counter):
    require(len(computed) == len(answers), "position count")
    for (idx, g, p), bits in zip(computed, answers, strict=True):
        require("".join(str(int(b)) for b in p) == bits, (key, idx, p, bits))
        require(g == sorted(g, reverse=True) and g[-1] == p[1], key)
        counter["targets"] += 1
        for i, x in enumerate(g):
            counter[f"G{i}"] += x
        counter["two_states"] += p[4] and p[5]
        counter["one_state"] += p[6]


def readback():
    header, *lines = (V / "v260/answers.jsonl").read_bytes().splitlines()
    require(
        json.loads(header)["pin"]
        == "e2c32e497da675b2c4bb3925b6e33903037b459a25d50f26e66c2317c05fe9a9",
        "v260",
    )
    seen = set()
    summary = defaultdict(Counter)
    for line in lines:
        key, *items = json.loads(line)
        a, b = key.split("-")
        deps = decode(int(a), 3)
        require(key not in seen and len(items) == 2, key)
        seen.add(key)
        for split, (_model, _overall, *answers) in enumerate(items):
            mode = "split" if split else "atomic"
            c = summary[mode]
            result, states, edges = graph(tuple(map(int, b)), deps, split)
            compare(key, result, answers, c)
            c["states"] += states
            c["edges"] += edges
            c["max_states"] = max(c["max_states"], states)
    require(len(seen) == 1600, "3 jobs")
    return summary


if __name__ == "__main__":
    print(dict(readback()))
