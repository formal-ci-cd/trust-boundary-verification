"""Audit external 75-bit observations. Never derive a workflow graph or run a solver."""

import json
import sys
from collections import Counter
from functools import cache
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v468"))
import inputs468 as source

PIN = "c97322ada3835ce35b920f4dae87189a3a37eb0a21db35257a8785fff20a208a"
G, P, M = 1, 2, 4
JOBS = "abcd"
SWAPS = ((2, 1, 0, 3), (0, 3, 2, 1), (2, 3, 0, 1))


@cache
def edges(mask):
    return frozenset((JOBS.index(a), JOBS.index(b)) for n, (a, b) in enumerate(source.EDGES) if mask & (1 << n))


@cache
def number(arcs):
    return sum(1 << source.EDGES.index((JOBS[a], JOBS[b])) for a, b in arcs)


@cache
def closure(mask):
    arcs = set(edges(mask))
    for mid in range(4):
        for a in range(4):
            for b in range(4):
                if (a, mid) in arcs and (mid, b) in arcs:
                    arcs.add((a, b))
    return number(frozenset(arcs))


@cache
def renamed(mask, perm):
    return number(frozenset((perm[i], perm[j]) for i, j in edges(mask)))


def family(bits):
    return frozenset(i for i, bit in enumerate(bits) if bit == "1")


@cache
def unpack(row):
    return tuple((family(row[i:i+8]), family(row[i+8:i+16]), row[i+16:i+18]) for i in range(3, 75, 18))


def union(group):
    result = 0
    for subset in group:
        result |= subset
    return result


def covers(old, new):
    return all(any((a & b) == a for b in new) for a in old)


def expands(left, right):
    if any(a > b for a, b in zip(left[:3], right[:3])):
        return False
    for (x, y, s), (u, v, t) in zip(unpack(left), unpack(right)):
        if not covers(x, u) or not covers(y, v) or any(a > b for a, b in zip(s, t)):
            return False
    return True


def af_mask(mask, fixed):
    return mask | P if not fixed and mask & G else mask


def readers(sf, af, fixed):
    if sf[:3] != af[:3]:
        return False
    for old, new in zip(unpack(sf), unpack(af)):
        for t in (0, 1):
            if {af_mask(m, fixed) for m in old[t]} != new[t]:
                return False
            expected = old[2][t] == "1" or (not fixed and bool(union(old[t]) & G))
            if expected != (new[2][t] == "1"):
                return False
    return True


@cache
def coherent(row, fixed, always):
    valid = {G, P} if fixed else {P | M, (G | P | M) if always else (G | M)}
    combined = 0
    for i, (saved, sent, common) in enumerate(unpack(row)):
        x, y = union(saved), union(sent)
        if 0 in saved or not sent <= valid or (x & 3) != (y & 3) or (y & M and not x & M):
            return False
        if common[0] != common[1] or ("1" in common and (x & 3) != 3):
            return False
        for phase, share in zip((saved, sent), common):
            if any(t & 3 == 3 for t in phase) and share == "0":
                return False
            if not fixed and any(not t & M for t in phase):
                return False
            if i in (0, 2):
                if (union(phase) & 3 == 3) != (share == "1"):
                    return False
            elif any(((t & ~G) | P) not in phase for t in phase if t & G):
                return False
        combined |= x
    return bool(combined & 3) and row[:3] == ("111" if combined & G else "100")


def normal(mask):
    # With only regular uploads and successful operations, only a root can win.
    roots = set(range(4)) - {j for _, j in edges(mask)}
    return "111" + "".join(("01000000" if i % 2 == 0 else "01100000") * 2 + "00"
                           if i in roots else "0" * 18 for i in range(4))


def check(rows):
    if source.sha(Path(source.__file__).read_bytes()) != PIN:
        raise ValueError("changed inputs468.py")
    if not isinstance(rows, list) or len(rows) != source.TOTAL or len(rows) != 139008:
        raise ValueError("expected the complete index-ordered list of 139008 rows")
    for i, value in enumerate(rows):
        if not isinstance(value, str) or len(value) != 75 or set(value) - {"0", "1"}:
            raise ValueError(f"missing or invalid observation {i}")
    tested, failed, examples = Counter(), Counter(), {}
    loss, loss_example = 0, None

    def test(name, ok, j):
        tested[name] += 1
        if not ok:
            failed[name] += 1
            if name not in examples:
                examples[name] = [source.key(*source.at(k)) for k in (i, j)]

    for i, row in enumerate(rows):
        dag, modes, split, fixed, allow, reader = source.at(i)
        test("row", coherent(row, fixed == "1", reader == "AFrw"), i)
        if modes == "NNNN" and fixed == "1":
            test("regular_roots", row == normal(dag), i)
        closed = closure(dag)
        if closed != dag:
            j = source.index(closed, modes, split, fixed, allow, reader)
            test("closure", row == rows[j], j)
        for name, perm in zip(("ac", "bd", "ac_bd"), SWAPS):
            j = source.index(renamed(dag, perm), "".join(modes[n] for n in perm), split, fixed, allow, reader)
            if i <= j:
                test(name, row[:3] == rows[j][:3] and
                     tuple(unpack(row)[n] for n in perm) == unpack(rows[j]), j)
        if split == "0":
            j = source.index(dag, modes, "1", fixed, allow, reader)
            expanded = rows[j]
            test("split_preserves", expands(row, expanded), j)
            pairs = list(zip(unpack(row), unpack(expanded)))
            test("split_sent", all(a[1] <= b[1] for a, b in pairs), j)
            if any(not a[0] <= b[0] for a, b in pairs):
                loss += 1
                if loss_example is None:
                    loss_example = [source.key(*source.at(k)) for k in (i, j)]
            order = edges(closed)
            if all(a == b or (a, b) in order or (b, a) in order
                   for a in range(4) if modes[a] == "R" for b in range(4)):
                test("split_no_interference", row == expanded, j)
        if fixed == "1":
            j = source.index(dag, modes, split, "0", allow, reader)
            test("release_success", expands(row, rows[j]), j)
            test("release_sent", all({(af_mask(t, False) if reader == "AFrw" else t) | M for t in a[1]} <= b[1]
                                     for a, b in zip(unpack(row), unpack(rows[j]))), j)
        if reader == "SFrw":
            j = source.index(dag, modes, split, fixed, allow, "AFrw")
            test("receiver", readers(row, rows[j], fixed == "1"), j)
    return {"rows": len(rows), "tested": dict(tested), "violations": dict(failed), "first": examples,
            "split_saved_exact_loss": loss, "first_split_saved_exact_loss": loss_example}


def selftest():
    # A different exact family may still preserve the old choices, at the same entry.
    assert covers({G}, {G | M}) and not {G} <= {G | M}
    assert not covers({G | M}, {G, M})
    a = normal(0)
    assert coherent(a, True, False) and readers(a, a, True)
    assert not coherent("100" + a[3:], True, False)
    assert not coherent("0" * 75, True, True)
    chain = number(frozenset({(0, 1), (1, 2), (2, 3)}))
    assert len(edges(closure(chain))) == 6
    assert normal(chain) == normal(closure(chain))
    for perm in SWAPS:
        assert renamed(renamed(chain, perm), perm) == chain
        assert tuple(unpack(normal(chain))[n] for n in perm) == unpack(normal(renamed(chain, perm)))
    try:
        check([])
    except ValueError:
        pass
    else:
        raise AssertionError("empty measurements")
    print("local relation controls passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        selftest()
    else:
        result = check(json.loads(Path(sys.argv[1]).read_bytes()))
        print(json.dumps(result, sort_keys=True, indent=2))
        if result["violations"]:
            raise SystemExit(1)
