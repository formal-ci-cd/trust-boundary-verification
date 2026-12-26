"""Use an unconditioned nonreachability certificate before refining each saved-entry mask."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v519"))
import recover519 as ref
from threshold516 import (
    cases,
    check_layout,
    encode,
    measure,
    names,
    one,
    pack,
    plain,
    read,
    require,
    sha,
    tools,
)

GROUPS = ["pilot", "rest", "ten", "large"]
EMPTY = "no_empty_mask"
SAVED = "delivery_object_0_saved"


def cohort(g):
    return (
        cases(g) if g in GROUPS[:2] else ref.group({"ten": "pilot", "large": "rest"}[g])
    )


def source(g):
    if g in GROUPS[:2]:
        return read((V / f"v516/{g}.json").read_bytes())["rows"]
    p = V / "v519" / ("pilot.json.gz" if g == "ten" else "rest.json.gz")
    return ref.load(p)["rows"] if p.is_file() else {}


def uncondition(q, s, p):
    pattern = f"(({SAVED} & history_{s}) & pending_b = {p})"
    require(q.count(pattern) == 1, pattern)
    return q.replace(pattern, SAVED)


def select(props, k):
    first = {plain(i): props[plain(i)] for i in range(8)}
    first[EMPTY] = uncondition(props["joint_0_0_0"], 0, 0)
    for name, s, p, m in names(k):
        require(uncondition(props[name], s, p) == first[plain(m) if m else EMPTY], name)
    require(
        len(props) == 8 + 8 * (k + 1) * (1 << k) and len(set(first.values())) == 9,
        "formula binding",
    )
    return first


def refined(k, answers):
    return [n for n, s, p, m in names(k) if answers[plain(m) if m else EMPTY]]


def unpack(bits, keys):
    require(len(keys) == len(bits) and set(bits) <= {"0", "1"}, "answer count")
    return {n: x == "1" for n, x in zip(sorted(keys), bits, strict=True)}


def combine(k, first, extra):
    require(
        set(first) == {plain(i) for i in range(8)} | {EMPTY}
        and set(extra) == set(refined(k, first)),
        "missing or extra",
    )
    return {
        **{plain(i): first[plain(i)] for i in range(8)},
        **{n: extra.get(n, False) for n, _, _, _ in names(k)},
    }


def filter_queries(d, b, order, meta, props, audit):
    original = (d / "probe.smv").read_bytes()
    mapping = (d / "probe.smv.map.json").read_bytes()
    require(
        sha(original) == meta["model"] and sha(mapping) == meta["mapping"],
        "full model binding",
    )
    m = read(mapping)
    k = (len(m["ir"]["jobs"]) - 3) // 2
    suffix = "".join(f"CTLSPEC NAME {n} := {q};\n" for n, q in props.items()).encode()
    require(original.endswith(suffix) and m["properties"] == props, "property binding")
    core = original[: -len(suffix)]
    require(b"CTLSPEC" not in core, "definitions")
    row = {"core": sha(core), "stages": []}

    def phase(label, chosen, seconds):
        w = d / label
        if not audit:
            w.mkdir()
        model = (
            core
            + "".join(f"CTLSPEC NAME {n} := {q};\n" for n, q in chosen.items()).encode()
        )
        mp = encode({**m, "properties": chosen, "primary_property": next(iter(chosen))})
        for n, content in [("probe.smv", model), ("probe.smv.map.json", mp)]:
            if not audit:
                (w / n).write_bytes(content)
            require((w / n).read_bytes() == content, n)
        h = {"model": sha(model), "mapping": sha(mp)}
        r = one(w, b, order, h, chosen, audit, limit=seconds)
        row["stages"].append({**h, **r, "seconds": seconds})
        if "unknown" in r:
            row["unknown"] = r["unknown"]
            return None
        return r["positive"]

    first = phase("global", select(props, k), 900)
    if first is None:
        return row
    chosen = {n: props[n] for n in refined(k, first)}
    extra = {}
    if chosen:
        remaining = int(900 - row["stages"][0]["elapsed_ms"] / 1000)
        if remaining < 1:
            row["unknown"] = "budget"
            return row
        extra = phase("joint", chosen, remaining)
        if extra is None:
            return row
    row["positive"] = combine(k, first, extra)
    return row


def setup():
    return {
        "tools": tools(),
        "plan": sha((D / "plan.md").read_bytes()),
        "selection": sha((V / "v519/expected.json.gz").read_bytes()),
        "small": sha((V / "v516/expected.json").read_bytes()),
    }


def check(g, doc):
    tasks = cohort(g)
    require(doc["setup"] == setup() and doc["rows"].keys() == tasks.keys(), g)
    old = source(g)
    require(not old or old.keys() == tasks.keys(), g)
    if g in GROUPS[:2]:
        reg = read((V / "v516/expected.json").read_bytes())["groups"][g]
    else:
        reg = {n: v[-2:] for n, v in ref.registered().items()}
    count = Counter()
    times = []
    for name, r in doc["rows"].items():
        k = len(tasks[name][0])
        sig, want = reg[name]
        require(sig == r["inputs"] and len(bytes.fromhex(r["core"])) == 32, name)
        base = old.get(name)
        if base:
            require(
                all(r[t] == base[t] for t in ("model", "mapping", "raw", "inputs")),
                name,
            )
        stages = r["stages"]
        require(len(stages) in (1, 2) and stages[0]["seconds"] == 900, name)
        for i, t in enumerate(stages):
            check_layout(t, "layout")
            require(
                t["rss_bytes"] > 0
                and t["elapsed_ms"] > 0
                and all(
                    len(bytes.fromhex(t[n])) == 32
                    for n in ("log", "model", "mapping", "solver")
                ),
                name,
            )
            if i:
                require(
                    t["seconds"] == int(900 - stages[0]["elapsed_ms"] / 1000)
                    and t["seconds"] >= 1,
                    name,
                )
        if "unknown" in r:
            require(
                "positive" not in r
                and (
                    r["unknown"] == stages[-1].get("unknown")
                    or (
                        r["unknown"] == "budget"
                        and len(stages) == 1
                        and stages[0]["elapsed_ms"] > 899000
                    )
                ),
                name,
            )
            count["unknown"] += 1
            continue
        first = stages[0]["positive"]
        keys = refined(k, first)
        require(
            len(stages) == 1 + bool(keys)
            and all(
                not x["exit"]
                and not x["timeout"]
                and x["layout"] == stages[0]["layout"]
                for x in stages
            ),
            name,
        )
        extra = stages[1]["positive"] if keys else {}
        answers = combine(k, first, extra)
        require(pack(answers) == r["positive"] == want, name)
        if k == 4:
            require(ref.decode(answers) == ref.minimal(tasks[name][0]), name)
        count.update(
            complete=1,
            total=len(want),
            direct=8 + len(extra),
            additional=1,
            derived=len(want) - 8 - len(extra),
            positive=want.count("1"),
            zero_mask=int(first[EMPTY]),
        )
        if base and "positive" in base:
            require(base["positive"] == r["positive"], name)
            count.update(paired=1, paired_answers=len(want))
            times.append(sum(s["elapsed_ms"] for s in stages) / base["elapsed_ms"])
    print(
        g,
        count,
        "time",
        median(times) if times else None,
        "shorter",
        sum(v < 1 for v in times),
        flush=True,
    )
    return count


def run(root, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == tools(),
        "tools",
    )
    for prior in GROUPS[: GROUPS.index(g)]:
        require(
            not check(prior, ref.load(root / prior / "results.json.gz"))["unknown"],
            prior,
        )
    folder = root / g
    if not audit:
        folder.mkdir()
    rows = {}
    with ThreadPoolExecutor(10 if g != "large" else 18) as pool:
        pending = {
            pool.submit(measure, folder, b, n, args, audit, verify=filter_queries): n
            for n, args in cohort(g).items()
        }
        for f in as_completed(pending):
            n = pending[f]
            r = rows[n] = f.result()
            if len(rows) % 120 == 0 or "unknown" in r:
                print(g, len(rows), n, r.get("unknown", "ok"), flush=True)
    doc = {"setup": setup(), "rows": rows}
    path = folder / "results.json.gz"
    if not audit:
        with path.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(ref.load(path) == doc, g)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in GROUPS:
            check(g, ref.load(D / f"{g}.json.gz"))
    else:
        root, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(root), Path(b).resolve(), g, bool(flags))
