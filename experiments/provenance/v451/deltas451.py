"""Do not equate equal answers with equal paths. Compare pinned XML, states and inputs separately."""

import gzip
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v427", "v450")]
from proof450 import NAME, PINS, dump, read, require, sample, sha
from replay427 import normalize, replay, xml


def fetch(v, stage):
    return read(gzip.decompress((D.parent / f"v{v}/{stage}.json.gz").read_bytes()))[
        "rows"
    ]


def inputs(group):
    refs = {}
    if group == "scale":
        before, after = (fetch(v, "scale") for v in (430, 440))
        require(before.keys() == after.keys(), "scope")
        for k, x in before.items():
            y = after[k]
            require(x["paths"].keys() == y["paths"].keys(), "paths")
            for n, p in x["paths"].items():
                refs[k + "_" + n] = (
                    k,
                    n,
                    [(x["result"], p[3]), (y["result"], y["paths"][n][3])],
                )
    else:
        for stage in ("pilot", "rest"):
            original = sample(stage)
            for k, r in fetch(450, stage).items():
                require(original[k][-1][NAME] == (r["normal"][0] == "1"), k)
                if r["normal"][2] is not None:
                    refs[k] = (
                        stage + "/" + k,
                        NAME,
                        [(r[v][1], r[v][2]["xml"]) for v in ("normal", "ag")],
                    )
    require(len(refs) == {"scale": 60, "concurrent": 652}[group], "count")
    return refs


def one(work, roots, group, item):
    tag, (k, n, entries) = item
    paths = []
    model = None
    for folder, log, (res, expected) in zip(
        roots,
        ["result.log", "result.log"]
        if group == "scale"
        else ["normal.json", "ag.json"],
        entries,
        strict=True,
    ):
        d = folder / k
        raw = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        if model is None:
            model = (raw, meta)
        require(model == (raw, meta), k)
        payload = (d / log).read_bytes()
        require(sha(payload) == res, (k, log))
        r = read(payload)
        target = r["selected_properties"][n]
        [w] = [t for t in r["witnesses"] if t["property"] == target]
        x, u, loops = normalize(w["states"], read(meta))
        with TemporaryDirectory(dir=work) as t:
            seed = Path(t) / "seed.xml"
            xml(seed, x, u)
            require(sha(seed.read_bytes()) == expected, k)
        paths.append((x, u, loops))
    (x, u, l), (y, v, m) = paths
    equal_state = x == y and l == m
    equal_input = u == v
    equal_actor = [z["actor"] for z in u] == [z["actor"] for z in v]
    counts = Counter()
    changed = []
    rerun = None
    if equal_state and not equal_input:
        for i, (a, b) in enumerate(zip(u, v, strict=True)):
            for var in sorted(a):
                if a[var] == b[var]:
                    continue
                affected = re.fullmatch(r"(choice|artifact_delete)_j(\d+)_s(\d+)", var)
                if not affected:
                    counts["other"] += 1
                    continue
                op, j, s = affected.groups()
                if a["actor"] != str(int(j) + 1):
                    reason = "different_job"
                elif x[i][f"pc_j{j}"] != "s" + s:
                    reason = "different_step"
                elif x[i + 1][f"outcome_j{j}_s{s}"] == "v736b6970706564":
                    reason = "skipped"
                else:
                    reason = "active_or_unresolved"
                counts[op + "_" + reason] += 1
                if reason in ("active_or_unresolved", "skipped"):
                    changed.append([i, var, a[var], b[var]])
        # Alternate between complete input vectors on successive transitions.
        with TemporaryDirectory(dir=work) as t:
            temp = Path(t)
            (temp / "pair.smv").write_bytes(raw)
            mixed = [a if i % 2 == 0 else v[i] for i, a in enumerate(u)]
            ans = replay(temp, x, mixed, False)
            rerun = ans[:2] + [mixed != u and mixed != v]
    return tag, {
        "xy": [t[1] for t in entries],
        "equal_state": equal_state,
        "equal_input": equal_input,
        "equal_actor": equal_actor,
        "changes": dict(counts),
        "details": changed,
        "replay": rerun,
    }


def check(group, rows):
    refs = inputs(group)
    require(rows.keys() == refs.keys(), "keys")
    counts = Counter()
    for tag, row in rows.items():
        pair = [t[1] for t in refs[tag][-1]]
        require(
            row["xy"] == pair
            and (pair[0] == pair[1]) == (row["equal_state"] and row["equal_input"]),
            tag,
        )
        require(row["equal_actor"] or not row["equal_input"], "actors")
        counts.update(
            paths=1,
            xml_diff=int(pair[0] != pair[1]),
            state_diff=int(not row["equal_state"]),
            input_diff=int(not row["equal_input"]),
            actor_diff=int(not row["equal_actor"]),
        )
        if row["equal_state"] and not row["equal_input"]:
            trial = row["replay"]
            require(
                trial
                and all(len(bytes.fromhex(k)) == 32 for k in trial[:2])
                and trial[2] == (trial[0] not in pair),
                tag,
            )
            counts.update(mixed=1, novel=int(trial[2]))
            counts.update(row["changes"])
        else:
            require(row["replay"] is None and not row["changes"], tag)
    print(group, counts, flush=True)


def run(work, old, new, both, group):
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    d = work / group
    d.mkdir()
    roots = [old, new] if group == "scale" else [both, both]
    with ProcessPoolExecutor(6) as pool:
        rows = dict(
            pool.map(
                one, repeat(d), repeat(roots), repeat(group), inputs(group).items()
            )
        )
    dump(d / "results.json", rows)
    check(group, rows)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run(*(Path(p) for p in sys.argv[1:-1]), sys.argv[-1])
    else:
        for g in ("scale", "concurrent"):
            check(g, read(gzip.decompress((D / f"{g}.json.gz").read_bytes())))
