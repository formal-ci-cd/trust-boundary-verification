"""Closed-form sender results and inverse tests for the four receiver subsets."""

from itertools import product

# Each word gives the final statuses of a and b, ordered by name.
SENT = {"I": ("DD", "DF", "FD", "FF"),
        "A": ("DD", "DF", "FK"),
        "B": ("DD", "FD", "KF")}
# D = success, F = failure, K = skipped. Only receive0 can soften a failure.
ACCEPT = {"D": "D", "A": "DFK", "F": "F", "K": "K", "X": ""}
DOMAINS = (tuple(SENT), "01", "u1", "SFA", tuple(ACCEPT), ("ab", "ba"), ("rw", "wr"), "01")
G, P, M = 1, 2, 4


def receipts(sent, fixed, gate, dep, names, allow):
    """Return feasible (receive0, receive1) restoration bits, including neither."""
    available = [sent["ab".index(name)] == "D" for name in names]
    active = gate == "A" or gate == ("S" if sent == "DD" else "F")

    def feasible(got, ready, present):
        if not (ready and present):
            return not got
        return got or fixed == "0"

    possible = set()
    for first, second in product((False, True), repeat=2):
        if not feasible(first, active, available[0]):
            continue
        status = "K" if not active else "D" if first or allow == "1" else "F"
        if feasible(second, status in ACCEPT[dep], available[1]):
            possible.add((first, second))
    return possible


def points(order, generation, terminal):
    """A group contains exactly the possible sender results at one checkpoint."""
    sent = [frozenset([s]) for s in terminal if s[generation] == "D"]
    pending = frozenset().union(*sent)
    if order == "I":
        saved = [*sent, pending]
    elif order == "AB"[generation]:
        saved = [pending]
    else:
        saved = sent
    return set(saved), set(sent)


def predict(order, fixed, token, gate, dep, names, rights, allow):
    args = (order, fixed, token, gate, dep, names, rights, allow)
    if any(not isinstance(v, str) or v not in tuple(domain) for v, domain in zip(args, DOMAINS)):
        raise ValueError(args)
    terminal = ("DD",) if fixed == "1" else SENT[order]
    observed = {s: receipts(s, fixed, gate, dep, names, allow) for s in terminal}
    # Each generation has exactly one consumer. Its permission is fixed at the initial point.
    aggregate = [False, False, False]
    bits = []
    for i, origin in enumerate("ab"):
        recipient = names.index(origin)
        write = rights[recipient] == "w"
        answered = [any(pair[recipient] for pair in group) for group in observed.values()]
        if any(answered):
            aggregate[0] = True
            aggregate[1] |= write
            aggregate[2] |= write and (origin == "a" or token == "u")
        for checkpoints in points(order, i, terminal):
            exact = set()
            for issued in ("01" if token == "u" else "1"):
                restored = G if write and (origin == "a" or issued == "0") else P
                for group in checkpoints:
                    outcome = 0
                    for s in group:
                        for pair in observed[s]:
                            outcome |= restored if pair[recipient] else M
                    if not outcome:
                        raise ValueError(("missing continuation", args, i, group))
                    exact.add(outcome)
            bits.extend(mask in exact for mask in range(8))
        bits.extend((False, False))
    return "".join("1" if hit else "0" for hit in aggregate + bits)
