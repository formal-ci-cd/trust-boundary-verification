"""Post-measurement explanation of the coefficients, on a simplified prefix system."""

from collections import Counter, deque

from measure341 import plan, require


def initial_assignments():
    # activity_r0, shared head, default write, conclusion_literals, event_literals.
    return 3 * 3 * 2 * 2 * 5


def step(state, parents, kind):
    helpers, built, receiver = state
    for j, x in enumerate(helpers):
        if x < 3 and all(helpers[p] == 3 for p in parents[j]):
            yield helpers[:j] + (x + 1,) + helpers[j + 1 :], built, receiver
    if built is None:
        yield helpers, "", receiver
    elif len(built) < 8:
        # Four writes and the first save succeed. The third save always runs.
        if len(built) < 5:
            choices = "S"
        elif len(built) == 7 and "F" in built:
            choices = "-"  # Fourth save skipped after earlier failure.
        else:
            choices = "SF"  # Either generation survives an overwrite attempt.
        for outcome in choices:
            yield helpers, built + outcome, receiver
    elif all(x == 3 for x in helpers):
        if receiver == "waiting":
            fatal = "F" in (built if kind == "R" else built[:-1])
            yield helpers, built, "s0" if fatal else "skipped"
        elif receiver == "s0":
            yield helpers, built, "done"


def explore(parents, kind):
    initial = ((0,) * len(parents), None, "waiting")
    dist = {initial: 0}
    queue = deque([initial])
    while queue:
        old = queue.popleft()
        for new in step(old, parents, kind):
            if new not in dist:
                dist[new] = dist[old] + 1
                queue.append(new)
    before = Counter(pc for pc, _, phase in dist if phase == "waiting")
    after = Counter(pc for pc, _, phase in dist if phase != "waiting")
    require(
        set(before.values()) == {18} and set(after) == {(3,) * len(parents)}, "product"
    )
    return len(before), len(dist) - sum(before.values()), max(dist.values()) + 1


if __name__ == "__main__":
    fixed = plan()["rows"]
    factor = initial_assignments()
    for kind in ("K", "R"):
        _, suffix, levels = explore([], kind)
        require(
            factor * suffix == (1440 if kind == "K" else 1620) and levels == 12, "base"
        )
        print(kind, "prefixes per vector", 18, "after activation or skip", suffix)
    n = 0
    for key, row in fixed.items():
        if row["pool"] != "small":
            continue
        parents = [[] for _ in range(row["h"])]
        for u, v in row["edges"]:
            parents[v].append(u)
        vectors, suffix, levels = explore(parents, row["kind"])
        require(
            str(vectors) == row["pc"]
            and levels == row["diameter"]
            and str(factor * (18 * vectors + suffix)) == row["states"],
            key,
        )
        n += 1
    require(n == 26, "small panel")
    print(n, "small prefix graphs agree with frozen predictions")
