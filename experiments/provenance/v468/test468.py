"""Structural checks and a deliberately small sample. Never enumerate the full panel here."""

from collections import Counter
from itertools import islice, permutations

from inputs468 import (
    DAGS, EDGES, FACTORS, JOBS, PILOT, PILOT_IDS, TOTAL, at, graph_mask, index, inputs,
    orbits, settings,
)
from forecast468 import forecasts, predict
from pairs468 import edge_pairs, legacy, pairs


def require(ok, context):
    if not ok:
        raise ValueError(context)


def dag_test():
    # Independent of the generator's topological orders: repeatedly remove sources.
    found = set()
    for mask in range(1 << 12):
        edges = {e for j, e in enumerate(EDGES) if mask & (1 << j)}
        todo = set(JOBS)
        while todo:
            roots = todo - {y for x, y in edges if x in todo}
            if not roots:
                break
            todo -= roots
        if not todo:
            found.add(mask)
    require(len(DAGS) == len(found) == 543 and found == set(DAGS), "acyclic coverage")
    require(Counter(d.bit_count() for d in DAGS) ==
            {0: 1, 1: 12, 2: 60, 3: 152, 4: 186, 5: 108, 6: 24}, "edge counts")
    classes = list(orbits())
    require(len(classes) == 31 and sum(map(len, classes)) == 543
            and set.union(*classes) == found, "orbits")
    require(len(PILOT) == len(PILOT_IDS) == 122 and
            set(Counter(at(i)[0] for i in PILOT_IDS).values()) == {2}, "pilot")
    require(TOTAL == 139008 and len(FACTORS) == len(set(FACTORS)) == 256, "size")
    for i in (*PILOT_IDS, 0, 255, 256, TOTAL - 1):
        require(index(*at(i)) == i and list(settings(i, i + 1)) == [at(i)], i)
    require(list(settings(TOTAL, TOTAL)) == [], "empty range")
    for i in (-1, TOTAL):
        try:
            at(i)
        except IndexError:
            continue
        raise ValueError(("bad index accepted", i))

    orders = {d: {seq for seq in permutations(JOBS)
                  if all(seq.index(x) < seq.index(y)
                         for n, (x, y) in enumerate(EDGES) if d & (1 << n))}
              for d in DAGS}
    counts = Counter()
    for d, e, redundant in edge_pairs():
        require((d ^ e).bit_count() == 1 and orders[e] <= orders[d]
                and (orders[e] == orders[d]) == redundant, (d, e))
        counts[redundant] += 1
    require(counts == {False: 1548, True: 468}, "edge controls")
    for kind in ("order", "redundant", "allow", "split", "no_overwrite"):
        for a, b in islice(pairs(kind), 5):
            left, right = at(a), at(b)
            changed = [j for j in range(6) if left[j] != right[j]]
            require(changed == [{"order": 0, "redundant": 0, "allow": 4}.get(kind, 2)], kind)
            if kind in ("split", "no_overwrite"):
                require((left[1] == "NNNN") == (kind == "no_overwrite"), kind)


def small_test():
    chain = graph_mask(zip("abc", "bcd"))
    reverse = graph_mask(zip("dcb", "cba"))
    closure = graph_mask((x, y) for x, y in EDGES if x < y)
    base = ("NNRN", "0", "1", "0", "SFrw")
    tolerant = ("NNRN", "0", "1", "1", "SFrw")
    none, g, p = "0" * 18, "01000000", "00100000"
    left = predict(chain, *base)
    right = predict(chain, *tolerant)
    require(left == "111" + g + g + "00" + 3 * none, "b failure blocks c")
    require(right == "111" + "00000100" + g + "00" + none + p + p + "00" + none,
            "tolerated b and d collisions create no generation")
    require(predict(closure, *tolerant) == right, "redundant needs")
    require(predict(chain, "NNRN", "1", *tolerant[2:]) == right, "serial split")
    require(predict(reverse, "NNNN", "0", "1", "0", "SFrw") ==
            "111" + 3 * none + "01100000" * 2 + "00", "fork choice shared by run")
    y = inputs(chain, *tolerant)
    require(y["source.yml"].count(b"continue-on-error: true") == 2
            and y["source.yml"].count(b"upload-artifact@v4") == 4
            and y["reader.yml"].count(b"download-artifact@v4") == 2
            and b"send_write_tokens" not in y["settings.json"], "fixture")
    for i in (0, 1, 240, 248, 255, 256, TOTAL - 1):
        bits = predict(*at(i))
        require(len(bits) == 75 and len(legacy(bits)) == 83 and bits[:3] in ("100", "111")
                and list(forecasts(i, i + 1)) == [(i, bits)], i)
    require(predict(*at(0)) == predict(*at(8)), "no replacement")
    print("543 DAGs, 31 isomorphism classes, 2016 edge additions, small checks passed")


if __name__ == "__main__":
    dag_test()
    small_test()
