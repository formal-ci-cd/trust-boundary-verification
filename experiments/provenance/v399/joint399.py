"""Ask four more CTL questions of the same seven-job system."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v391", "v397")]
from compare397 import covers, evaluate, pairs, parse, prediction
from ends391 import ctl, encode, expected, inputs, need, read, sha

TOOLS = [
    "9ced2f7a1c6b86d36dfdf226d0d4c7184208c287797d3787fdfffeeefcfbcc5f",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
SEED = "0000010-0-DDDDD", "0004010-0-DDDDD"


def extra(k):
    states, _ = evaluate(k)
    return {
        f"joint399_{i}": any(j[4] == "S" and j[i] != "S" for j, _, _ in states)
        for i in range(4)
    }


def selected():
    group = []
    for a, b in pairs("DDDDD"):
        if prediction(a, b)[0] or expected(a) != expected(b):
            continue
        c, d = [covers(parse(k)[0], 4) for k in (a, b)]
        [i] = d - c
        need(d == c | {i}, "one new parent")
        for mode in ("AAAAA", "DDDDD"):
            x, y = a[:-5] + mode, b[:-5] + mode
            q = f"joint399_{i}"
            left, right = extra(x)[q], extra(y)[q]
            need(
                (left == right if mode == "AAAAA" else left and not right), "prediction"
            )
            group.append([x, y, i, left, right])
    need(len(group) == 78 and any((a, b) == SEED for a, b, *_ in group), "matches")
    return group


def registry():
    group = selected()
    keys = sorted({k for a, b, *_ in group for k in (a, b)})
    rows = {
        k: [{n: sha(v) for n, v in inputs(k).items()}, expected(k), extra(k)]
        for k in keys
    }
    return {"pairs": group, "models": len(rows), "digest": sha(encode(rows))}, rows


def trial(d, b, k, entry, audit):
    x = d / k
    if not audit:
        x.mkdir()
    y = inputs(k)
    hashes, first, new = entry
    need(hashes == {n: sha(blob) for n, blob in y.items()}, "sources")
    raw, meta = ctl.original(x / "source", b, y, audit)
    m = read(meta)
    before, props = ctl.questions(k, m, raw, first)
    slots = [
        next(
            i
            for i, j in enumerate(m["ir"]["jobs"])
            if j["id"] == name and j["run"] == 0
        )
        for name in ctl.LABELS
    ]
    head, tail = before.split(b"CTLSPEC FALSE;\n")
    definitions = ""
    additions = ""
    for i, name in enumerate(new):
        definitions += f"  {name} := boundary_outcome_end & pc_j{slots[4]} = done & pc_j{slots[i]} != done;\n"
        props[name] = f"AG !{name}"
        additions += f"CTLSPEC {props[name]};\n"
    probe = (
        head + definitions.encode() + b"CTLSPEC FALSE;\n" + tail + additions.encode()
    )
    need(len(props) == 52 and b"joint399_" not in before, "extension")
    obs = ctl.run(x / "check", probe, props, {**first, **new}, m, 180, audit)
    need(not obs.get("unknown") and not obs["errors"] and len(obs["answers"]) == 52, k)
    return {
        "model": sha(raw),
        "map": sha(meta),
        "before": sha(before),
        "after": sha(probe),
        "answers": obs["answers"],
        "log": obs["log"],
    }


def check(out, reg, sample):
    need(out["tools"] == TOOLS and out["rows"].keys() == set(sample), "cohort")
    for k, v in out["rows"].items():
        _, a, b = reg[k]
        need(
            v["answers"] == {**a, **b}
            and len(v["answers"]) == 52
            and v["before"] != v["after"],
            k,
        )
        need(
            all(
                len(bytes.fromhex(v[n])) == 32
                for n in ("model", "map", "before", "after", "log")
            ),
            "receipt",
        )
    print(len(sample), "models", 52 * len(sample), "answers", flush=True)


def main(root, b, which, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamp():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    plan, reg = registry()
    need(
        stamp() == TOOLS and plan == read((D / "expected.json").read_bytes()), "frozen"
    )
    pilot = {k[:-5] + m for k in SEED for m in ("AAAAA", "DDDDD")}
    need(which in ("pilot", "rest"), "group")
    if which == "rest":
        check(read((root / "pilot/results.json").read_bytes()), reg, pilot)
    dest = root / which
    if not audit:
        dest.mkdir()
    selected = sorted(pilot if which == "pilot" else reg.keys() - pilot)
    with ThreadPoolExecutor(4) as pool:
        jobs = {k: pool.submit(trial, dest, b, k, reg[k], audit) for k in selected}
        out = {"tools": stamp(), "rows": {k: t.result() for k, t in jobs.items()}}
    need(stamp() == TOOLS, "version")
    check(out, reg, selected)
    p = dest / "results.json"
    if not audit:
        p.write_bytes(encode(out))
    need(out == read(p.read_bytes()), "recheck")


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        import json

        print(json.dumps(registry()[0], indent=2, sort_keys=True))
    elif len(sys.argv) == 1:
        plan, reg = registry()
        need(plan == read((D / "expected.json").read_bytes()), "scope")
        a, b = [read((D / (k + ".json")).read_bytes()) for k in ("pilot", "rest")]
        need(
            a["tools"] == b["tools"] and a["rows"].keys().isdisjoint(b["rows"]), "pool"
        )
        check({"rows": {**a["rows"], **b["rows"]}, "tools": a["tools"]}, reg, reg)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
