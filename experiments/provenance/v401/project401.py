"""Take a joint projection of reachable terminal valuations; never combine marginal answers."""

import gzip
import lzma
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import repeat
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v398", "v391", "v397", "v357")]
from compare397 import covers, evaluate, parse
from decision357 import blocks, follow, grouped
from register398 import encode, fixed, need, read, sha

SEND = ("preA", "preB", "postA", "postB", "publish")
RECV = ("onsuccess", "onfailure")
LABELS = {"done": "S", "skipped": "K", "failed": "F", "cancelled": "C"}
STEP = {
    "v" + s.encode().hex(): t
    for s, t in (("success", "S"), ("failure", "F"), ("pending", "P"), ("skipped", "K"))
}


@lru_cache(maxsize=8)
def segments(seed):
    order, codes, schema, fields = read(seed)
    result = []
    for (start, end, groups), (first, last, variables) in zip(
        blocks(order, codes), grouped(order), strict=True
    ):
        need(start == first and last == end, "chunk")
        obs = [
            (fields.index(n), n, indices)
            for n, indices in variables.items()
            if n in fields
        ]
        parts = defaultdict(list)
        for group in groups:
            values = []
            for ix, n, indices in obs:
                code = 0
                for pos in indices:
                    code = 2 * code + group[0][pos - start]
                value = schema[n][1][codes[n][code]]
                if ix < 7:
                    if value not in LABELS:
                        break
                    digit = LABELS[value]
                elif ix < 12:
                    digit = STEP.get(value, "?")
                else:
                    digit = {"TRUE": "1", "FALSE": "0"}[value]
                values.append((ix, digit))
            else:
                parts[tuple(values)].extend(group)
        result.append((start, end, parts))
    return result


def decode(row, receipts):
    order, codes, leaves, roots, table = row["graph"]
    need(leaves == ["FALSE", "TRUE"], "diagram")
    slots = [row["jobs"].index([int(n in RECV), n]) for n in SEND + RECV]
    fields = (
        [f"pc_j{i}" for i in slots] + [f"outcome_j{i}_s1" for i in slots[:5]] + receipts
    )
    need(len(set(fields)) == 14 and set(fields) <= set(codes), "joint fields")
    live = {"_" * 14: {roots[1]}}
    for start, end, parts in segments(encode([order, codes, row["schema"], fields])):
        nxt = defaultdict(set)
        for label, nodes in live.items():
            skip = all(n < 0 or table[n][0] >= end for n in nodes)
            for fragment, words in parts.items():
                dest = (
                    nodes
                    if skip
                    else {follow(table, n, w, start) for w in words for n in nodes}
                    - {-1}
                )
                if dest:
                    chars = list(label)
                    for i, c in fragment:
                        chars[i] = c
                    nxt["".join(chars)].update(dest)
        live = nxt
    need(
        live and all(nodes == {-2} and "_" not in s for s, nodes in live.items()),
        "end states",
    )
    return sorted(live)


def project(d, k):
    packed = (d / (k + ".log.gz")).read_bytes()
    rec = (d / (k + ".graph.gz")).read_bytes()
    row = read(gzip.decompress(rec))
    mtxt = read(gzip.decompress(packed))[f"{k}/source/pair.smv.map.json"].encode()
    m = read(mtxt)
    need(
        row["mapping"] == sha(mtxt)
        and row["jobs"] == [[j["run"], j["id"]] for j in m["ir"]["jobs"]],
        "mapping",
    )
    sources = {v["id"]: v for v in m["objects"]}
    recvs = {}
    for ref in m["object_receipts"]:
        obj = sources[ref["object"]]
        need(
            obj["name"] == "report"
            and row["jobs"][obj["job"]] == [0, "publish"]
            and obj["step"] == 1
            and ref["step"] == 0,
            "site",
        )
        recvs[row["jobs"][ref["job"]][1]] = ref["received"] + "_pr_restored"
    need(len(m["object_receipts"]) == 2 and recvs.keys() == set(RECV), "history")
    fields = [recvs[n] for n in RECV]
    return [sha(packed), sha(rec), fields, decode(row, fields)]


def normalize(items):
    obs = set()
    for s in items:
        jobs = s[:7]
        raw = s[7:12]
        dest = {"00": "-", "10": "R", "01": "W"}.get(s[12:], "?")
        mapped = "".join(
            "K" if j == "K" and r in "PK" else r if j != "K" and r in "SF" else "?"
            for j, r in zip(jobs[:5], raw, strict=True)
        )
        obs.add((jobs, mapped, dest))
    return obs


def analyze(data, pilot):
    plan, ref = fixed()
    if pilot:
        ref = {tuple(p): ref[tuple(p)] for p in plan["pilot"]}
    need(data.keys() == {k for pair in ref for k in pair}, "inputs")
    external = {}
    for f in ("pilot", "rest"):
        external.update(read((D.parent / f"v399/{f}.json").read_bytes())["rows"])
    observed = {}
    counts = Counter()
    differences = {}
    for k, (_, _, _, items) in data.items():
        actual = observed[k] = normalize(items)
        want, _ = evaluate(k)
        counts["settings"] += 1
        counts["raw_tuples"] += len(items)
        counts["observed_tuples"] += len(actual)
        counts["expected_tuples"] += len(want)
        counts["extra"] += len(actual - want)
        counts["missing"] += len(want - actual)
        for s in items:
            counts["pending"] += s[7:12].count("P")
            counts["skipped"] += s[7:12].count("K")
        if actual != want:
            differences[k] = {
                "extra": sorted(actual - want),
                "missing": sorted(want - actual),
            }
        if k in external:
            for i in range(4):
                value = any(job[4] == "S" and job[i] != "S" for job, _, _ in actual)
                counts["rechecked"] += 1
                counts["ctl_diff"] += int(
                    value != external[k]["answers"][f"joint399_{i}"]
                )
    for a, b in ref:
        [ix] = covers(parse(b)[0], 4) - covers(parse(a)[0], 4)
        s, t = [
            any(j[4] == "S" and j[ix] != "S" for j, _, _ in observed[key])
            for key in (a, b)
        ]
        changed = observed[a] != observed[b]
        prefix = a[-5:]
        counts[prefix + f"-{int(changed)}{int(s)}{int(t)}"] += 1
        counts["rule_mismatch"] += int(
            (changed != (s and not t) or t)
            if prefix == "DDDDD"
            else (changed or s != t)
        )
    return {"counts": counts, "differences": differences}


def run(root, output, pilot):
    plan, ref = fixed()
    pairs = plan["pilot"] if pilot else ref
    keys = sorted({k for pair in pairs for k in pair})
    raw = read((root / ("pilot.json" if pilot else "full.json")).read_bytes())
    need(raw["spec"] == plan and raw["models"].keys() == set(keys), "fixed model set")
    with ProcessPoolExecutor(4) as pool:
        data = dict(
            zip(
                keys,
                pool.map(project, repeat(root / "models"), keys, chunksize=12),
                strict=True,
            )
        )
    need(all(stamps[:2] == raw["models"][k][:2] for k, stamps in data.items()), "v398")
    summary = analyze(data, pilot)
    print(summary["counts"], list(summary["differences"])[:4], flush=True)
    output.mkdir()
    (output / "summary.json").write_bytes(encode(summary))
    (output / "projections.json.xz").write_bytes(lzma.compress(encode(data), preset=4))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run(Path(sys.argv[1]), Path(sys.argv[2]), "--pilot" in sys.argv)
    else:
        rows = read(lzma.decompress((D / "projections.json.xz").read_bytes()))
        summary = analyze(rows, False)
        need(read((D / "summary.json").read_bytes()) == read(encode(summary)), "counts")
        print(summary["counts"])
