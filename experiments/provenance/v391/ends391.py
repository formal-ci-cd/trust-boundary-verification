"""Compare sets of logical valuations, including aliases of each finite scalar."""

import gzip
import json
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v375", "v357")]
import run357 as bdd
import run375 as ctl
from decision357 import blocks, follow, grouped, measure, need
from register375 import MODES, expected, inputs
from run357 import read, sha

TOOLS = [
    "a4b6f285900ff81a58e305560a8481eae6e1f71639f539beaa72bcc123e7271c",
    ctl.TOOLS[1],
]
FINISHED = {"done", "failed", "cancelled", "skipped"}


def pairs():
    for m in MODES:
        yield "0000004-d-" + m, "0000014-d-" + m
    yield "0000004-d-DDDDD", "0000006-d-DDDDD"


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def observe(d, k, b, audit):
    x = d / k
    if not audit:
        x.mkdir()
    raw, meta = ctl.original(x / "source", b, inputs(k), audit)
    m = read(meta)
    want = expected(k)
    probe, questions = ctl.questions(k, m, raw, want)
    obs = ctl.run(x / "source/questions", probe, questions, want, m, 180, audit)
    need(not obs.get("unknown") and not obs["errors"] and len(obs["answers"]) == 48, k)
    source = {
        "model": sha(raw),
        "mapping": sha(meta),
        "pool": "small",
        "order": sha((x / "source/questions/byjob.ord").read_bytes()),
    }
    stats = bdd.trial(x / "bdd", x / "source", source, audit)
    graph = read((x / "bdd/encoded.json").read_bytes())
    schema = {
        key: (v["kind"], sorted(bdd.domain(v["domain"])))
        for key, v in m["variables"].items()
        if v["kind"] in ("VAR", "FROZENVAR")
    }
    jobs = [(j["run"], j["id"]) for j in m["ir"]["jobs"]]
    return {
        **source,
        "probe": sha(probe),
        "log": obs["log"],
        "answers": obs["answers"],
        "summary": stats,
        "jobs": jobs,
        "schema": schema,
        "graph": graph,
    }


def select(order, decoder, schema, pcs):
    # Each logical assignment to the current chunk may have several bit encodings.
    for (start, end, variables), (lo, hi, alts) in zip(
        grouped(order), blocks(order, decoder), strict=True
    ):
        need((lo, hi) == (start, end), "partition")
        keep = []
        for group in alts:
            ok = True
            for name, indices in variables.items():
                if name not in pcs:
                    continue

                def label(bits, indices=indices, start=start, name=name):
                    pos = 0
                    for i in indices:
                        pos = 2 * pos + bits[i - start]
                    return schema[name][1][decoder[name][pos]]

                val = label(group[0])
                need(all(label(bits) == val for bits in group), "decode")
                ok &= val in FINISHED
            if ok:
                keep.append(group)
        yield start, end, keep


def compare(left, right, pcs, root_index):
    a = left["graph"]
    b = right["graph"]
    need(
        a[:3] == b[:3]
        and left["schema"] == right["schema"]
        and left["jobs"] == right["jobs"],
        "incompatible encoding",
    )
    order, decoder = a[:2]
    need(pcs <= decoder.keys(), "pc coverage")

    def advance(table, nodes, group, start):
        if not nodes:
            return nodes
        r = {follow(table, n, v, start) for n in nodes for v in group}
        r.discard(-1)
        return frozenset({-2} if -2 in r else r)

    init = lambda g: frozenset([g[3][root_index]]) - {-1}
    live = Counter({(init(a), init(b)): 1})
    for start, end, groups in select(order, decoder, left["schema"], pcs):
        nxt = Counter()
        for (sa, sb), mass in live.items():
            if all(
                n < 0 or g[4][n][0] >= end for g, s in ((a, sa), (b, sb)) for n in s
            ):
                nxt[sa, sb] += mass * len(groups)
                continue
            for group in groups:
                x = advance(a[4], sa, group, start)
                y = advance(b[4], sb, group, start)
                if x or y:
                    nxt[x, y] += mass
        live = nxt
    need(all(s in (set(), {-2}) for pair in live for s in pair), "incomplete")
    yes, no = frozenset({-2}), frozenset()
    return [live[yes, no], live[yes, yes], live[no, yes]]


def verify(data):
    need(data["tools"] == TOOLS, "binaries")
    rows = data["rows"]
    need(set(rows) == {k for pair in pairs() for k in pair}, "inventory")
    for k, r in rows.items():
        need(
            r["answers"] == expected(k)
            and sha(encode(r["graph"])) == r["summary"]["projection"],
            "diagram",
        )
        for f, n in measure(r["graph"]).items():
            need(r["summary"][f] == n, (k, f))
        need(
            set(r["graph"][1])
            == {x for x, (_, vs) in r["schema"].items() if len(vs) > 1},
            "fields",
        )
    result = {}
    for a, b in pairs():
        x, y = rows[a], rows[b]
        senders = {f"pc_j{i}" for i, j in enumerate(x["jobs"]) if j[0] == 0}
        alljobs = {f"pc_j{i}" for i in range(len(x["jobs"]))}
        need(len(alljobs) == 7 and len(senders) == 5, "scope")
        r = {}
        for phase, pcs, which in (
            ("initial", set(), 0),
            ("reachable", set(), 1),
            ("sent", senders, 1),
            ("end", alljobs, 1),
        ):
            u, v, w = compare(x, y, pcs, which)
            need(v + u > 0 and v + w > 0, "nonempty")
            if not pcs:
                need(
                    [u + v, w + v] == [int(t["summary"][phase]) for t in (x, y)],
                    "marginals",
                )
            r[phase] = [u, v, w]
        r["different"] = [
            n for n in sorted(x["answers"]) if x["answers"][n] != y["answers"][n]
        ]
        result[b] = r
    return result


def main(d, b, audit):
    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == TOOLS, "tools")
    if not audit:
        d.mkdir()
    keys = sorted({k for p in pairs() for k in p})
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(observe, d, k, b, audit) for k in keys}
        rows = {k: j.result() for k, j in jobs.items()}
    need(tools() == TOOLS, "tools")
    packed = encode({"tools": TOOLS, "rows": rows})
    output = d / "graphs.json.gz"
    if not audit:
        output.write_bytes(gzip.compress(packed, mtime=0))
    need(gzip.decompress(output.read_bytes()) == packed, "archive")
    r = verify(read(packed))
    if not audit:
        bdd.dump(d / "results.json", r)
    need(read((d / "results.json").read_bytes()) == r, "report")
    for k, v in r.items():
        print(k, v["end"], len(v["different"]))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
    else:
        data = read(gzip.decompress((D / "graphs.json.gz").read_bytes()))
        need(verify(data) == read((D / "results.json").read_bytes()), "counts")
        print(len(data["rows"]), "diagrams checked")
