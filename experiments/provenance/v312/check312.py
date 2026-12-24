"""Validate entry and arbitrary checkpoint classifications with a strict NuSMV answer protocol."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from expect312 import KEYS, V, frozen, material, registry, sha

sys.path[:0] = [str(V / "v301"), str(V / "v283")]
from check301 import dump, measure, read
from compare283 import bind, require

LOCK = "866e51702ff8e0f14646e0f0909b530fffbf95381624f9c1257be2ff98fe2fe5"


def prepare(key, row):
    seq, gate, bit, number = key.split("-")
    files = material(seq, gate, bit == "1")
    require(row["hashes"] == {n: sha(y) for n, y in files.items()}, key)
    bind(files, int(number), len(seq) + 1)
    cfg = read(files["settings.json"])
    cfg["classify_completions"] = True
    files["settings.json"] = frozen(cfg)
    return files, cfg["denied_artifact_route"]


def probe(rule, m, model):
    require(
        m["primary_property"] == "no_denied_artifact_restored"
        and m["disable_cancel_input"]
        and m["require_artifact_selection"],
        "mode",
    )
    bound = m["run_pair"]["denied_artifact_route"]
    [o] = [x for x in m["objects"] if x["id"] == bound["object"]]
    [r] = [x for x in m["object_receipts"] if x["received"] == bound["received"]]
    require(
        bound["rule"] == rule
        and (o["job"], o["step"], o["name"], r["job"], r["step"], r["object"])
        == (0, rule["from_step"], "sample", 1, 0, o["id"]),
        "binding",
    )
    core, sep, tail = model.partition(b"CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "tail"
    )
    props = {}
    for p in ("denied", "pr"):
        for t in ("saved", "sent"):
            for suffix in KEYS:
                k = f"no_{p}_outcome_{t}{suffix}"
                formula = m["properties"][k]
                require(
                    model.count(f"CTLSPEC NAME {k} := {formula};\n".encode()) == 1, k
                )
                props[k] = formula
    return core + b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {s};\n".encode() for s in props.values()
    ), props


def one(d, b, audit, pair):
    key, row = pair
    files, rule = prepare(key, row)
    return measure(
        key,
        {"hashes": {k: sha(v) for k, v in files.items()}},
        d,
        b,
        audit,
        files,
        partial(probe, rule),
    )


def panel(pilot):
    cases = registry()
    require(sha(frozen(cases)) == LOCK, "pin")
    pairs = {
        f"{k}-{i}": v for k, v in cases.items() for i in range(len(v["answers"]) - 1)
    }
    require(len(pairs) == 5832, "routes")
    return {k: pairs[k] for k in sorted(pairs)[::211]} if pilot else pairs


def score(rows, ref):
    require(sorted(x[0] for x in rows) == sorted(ref), "inventory")
    wrong = []
    unknown = []
    groups = {"selected": {}, "all": {}}
    for k, v, *_ in rows:
        if v is None:
            unknown.append(k)
            continue
        require(len(v) == 52 and set(v) <= set("01"), k)
        root, i = k.rsplit("-", 1)
        a = ref[k]["answers"]
        if v != a[1 + int(i)] + a[0]:
            wrong.append([k, v, a[1 + int(i)] + a[0]])
        groups["selected"][k] = v[:26]
        require(groups["all"].setdefault(root, v[26:]) == v[26:], "aggregate")
    out = {"wrong": wrong, "unknown": unknown}
    for tag, values in groups.items():
        out[tag] = {
            "n": len(values),
            "counts": [t.count("1") for t in zip(*values.values(), strict=True)],
            "saved": dict(Counter(v[:13] for v in values.values())),
        }
    return out


def report(result):
    print(
        "unknown",
        len(result["unknown"]),
        result["unknown"][:2],
        "wrong",
        len(result["wrong"]),
        result["wrong"][:2],
    )
    for k in ("selected", "all"):
        print(k, result[k]["n"], result[k]["counts"])


def main(d, b, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = panel(pilot)
    if not audit:
        d.mkdir()

    def stamp():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    with ThreadPoolExecutor(12) as pool:
        rows = list(pool.map(partial(one, d, b, audit), ref.items()))
    require(
        stamp() == tools and {f.stem for f in d.glob("*.zip")} == ref.keys(),
        "inventory",
    )
    out = {"pin": LOCK, "tools": tools, "rows": rows, "summary": score(rows, ref)}
    p = d / "results.json"
    if not audit:
        dump(p, out)
    require(read(p.read_bytes()) == out, "result")
    report(out["summary"])
    if pilot:
        require(not out["summary"]["wrong"] and not out["summary"]["unknown"], "pilot")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        header, *rows = map(
            read, Path(__file__).with_name("answers.jsonl").read_bytes().splitlines()
        )
        stats = score(rows, panel(False))
        require(header["pin"] == LOCK and stats == header["summary"], "summary")
        report(stats)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--pilot" in sys.argv,
            "--audit" in sys.argv,
        )
