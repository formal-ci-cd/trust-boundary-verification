"""Read only the compact v470 ledger. No compiler, solver, predictors or older counters."""

import gzip
import json
from collections import Counter
from hashlib import sha256
from itertools import permutations
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "v470"
EDGES = tuple(permutations(range(4), 2))


def reach(mask):
    """Double the path length bound per round, then exclude reachability of self."""
    after = [{b for j, (a, b) in enumerate(EDGES) if a == u and mask >> j & 1}
             for u in range(4)]
    for _ in range(3):
        after = [out.union(*(after[v] for v in out)) for out in after]
    if not any(v in out for v, out in enumerate(after)):
        return after


def projected(row):
    # Columns containing the required ending(s), plus entry, stuck and same-initial.
    columns = ("01234567", "1357", "2367", "4567", "37", "57", "67", "7", "0")
    chosen = list(row[:3])
    phases = [[], []]
    for base in range(3, 75, 18):
        for phase in (0, 1):
            start = base + 8 * phase
            flags = row[start:start + 8]
            phases[phase].append(flags)
            chosen.extend("1" if any(flags[int(j)] == "1" for j in group) else "0"
                          for group in columns)
            chosen.append(row[base + 16 + phase])
    return "".join(chosen), *map("".join, phases)


def recount():
    registry = json.loads((SOURCE / "registration.json").read_bytes())
    rows = {}
    models = {}
    for g in ("pilot", "rest"):
        doc = json.loads(gzip.decompress((SOURCE / f"{g}.json.gz").read_bytes()))
        for i, x, model, n in doc["rows"]:
            if i in rows or n != 178 or len(x) != 75 or set(x) - {"0", "1"}:
                raise ValueError((g, i))
            if models.setdefault(model, x) != x:
                raise ValueError(("one model, unequal answers", i))
            rows[i] = x
    graphs = {m: r for m in range(4096) if (r := reach(m)) is not None}
    offset = {m: 256 * i for i, m in enumerate(graphs)}
    if len(graphs) != 543 or sorted(rows) != list(range(len(graphs) * 256)):
        raise ValueError("missing rows or unexpected graph layout")
    digest = sha256()
    for i in range(len(rows)):
        digest.update(f'[{i},"{rows[i]}"]\n'.encode())
    if digest.hexdigest() != registry["answers"]:
        raise ValueError("prediction commitment mismatch")
    profile = {x: projected(x) for x in set(rows.values())}
    counts = {k: Counter() for k in ("order", "redundant", "allow", "split", "no_overwrite")}

    def compare(k, i, j):
        x, y = rows[i], rows[j]
        if x == y:
            label = "unchanged"
        elif x[:3] != y[:3]:
            label = "aggregate"
        else:
            old, saved, sent = profile[x]
            prev, later, final = profile[y]
            if old != prev:
                label = "old"
            elif saved != later and sent != final:
                label = "extra_both"
            elif saved != later:
                label = "extra_saved"
            elif sent != final:
                label = "extra_sent"
            else:
                raise ValueError(("unclassified difference", i, j))
        counts[k][label] += 1

    for mask, start in offset.items():
        for j, (a, b) in enumerate(EDGES):
            end = offset.get(mask | (1 << j))
            if end is not None and end != start:
                kind = "redundant" if b in graphs[mask][a] else "order"
                for delta in range(256):
                    compare(kind, start + delta, end + delta)
        for delta in range(256):
            i = start + delta
            if delta % 4 < 2:
                compare("allow", i, i + 2)
            if delta % 16 < 8:
                compare("no_overwrite" if delta < 16 else "split", i, i + 8)
    return {"rows": len(rows), "models": len(models), "answers": digest.hexdigest(),
            "aggregate": Counter(x[:3] for x in rows.values()),
            "old_profiles": len({x[0] for x in profile.values()}),
            "profiles": len(profile), "pairs": counts}


if __name__ == "__main__":
    print(json.dumps(recount(), indent=2, sort_keys=True))
