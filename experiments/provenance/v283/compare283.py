"""Verify the extra CTL queries without changing the transition system or old rules."""

import json
import resource
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v273"))
from serial273 import (
    DENIED,
    PIN,
    design,
    dump,
    frozen,
    inputs,
    parse,
    read,
    require,
    run,
    sha,
)

EXTRA = [
    f"no_{p}_outcome_{t}_same_initial"
    for p in ("denied", "pr")
    for t in ("saved", "sent")
]
from check248 import PUBLIC


def bind(y, idx, n):
    cfg = read(y["settings.json"])
    cfg.update(
        trace_run_pair=[0, 1],
        trace_pr_placement="outcomes",
        disable_cancel_input=True,
        denied_artifact_route={
            "name": "sample",
            "from_job": "build",
            "from_step": n + idx,
            "to_job": "inspect",
            "to_step": 0,
        },
    )
    y["settings.json"] = frozen(cfg)
    return y


def checked_map(readfile, name, model):
    data = read(readfile(name + ".map.json"))
    # The existing map binds the full SMV, including its named CTL questions.
    binding = data.pop("denied_route_binding")
    canonical = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()
    require(
        binding
        == sha(
            b"workflow-smv:denied-route:v1\0"
            + len(model).to_bytes(8, "big")
            + model
            + canonical
        ),
        name,
    )
    return data


def probe(readfile, key):
    before = readfile("before.smv")
    model = readfile("after.smv")
    old = checked_map(readfile, "before.smv", before)
    new = checked_map(readfile, "after.smv", model)
    props = new["properties"]
    require(old["primary_property"] == new["primary_property"] == DENIED[1], key)
    require(props.keys() - old["properties"].keys() == set(EXTRA), key)
    for name in EXTRA:
        at = name.removeprefix("no_").removesuffix("_same_initial")
        prefix = at.rsplit("_", 1)[0]
        value = f"!(EF ({at} & EF {prefix}_yes) & EF ({at} & EF {prefix}_no))"
        require(
            props[name] == value
            and model.count(f"CTLSPEC NAME {name} := {value};\n".encode()) == 1,
            name,
        )
    require(
        {k: v for k, v in props.items() if k not in EXTRA} == old["properties"], key
    )
    require(
        {k: v for k, v in new.items() if k != "properties"}
        == {k: v for k, v in old.items() if k != "properties"},
        key,
    )
    require(
        b"".join(
            l
            for l in model.splitlines(keepends=True)
            if not (l.startswith(b"CTLSPEC NAME ") and b"_same_initial :=" in l)
        )
        == before,
        key,
    )
    body = model.split(b"CTLSPEC NAME ", 1)[0]
    chosen = {k: props[k] for k in DENIED + EXTRA[:2] + PUBLIC + EXTRA[2:]}
    return body + b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {v};\n".encode() for v in chosen.values()
    ), chosen


def one(d, old, b, k, i, ref, audit):
    y = bind(inputs(k, ref), i, len(ref["expected"]))
    key = f"{k}-{i}"
    cfg = read(y["settings.json"])
    cfg["compare_initial_outcomes"] = True
    y["extra.json"] = frozen(cfg)
    base = ["compile", "source.yml", "reader.yml", "--scenario"]
    a = [str(old), *base, "settings.json", "--output", "before.smv"]
    c = [
        str(b),
        *base,
        *(["extra.json"] if i % 2 else ["settings.json", "--compare-initial-outcomes"]),
        "--output",
        "after.smv",
    ]
    q = ["NuSMV", "-ctt", "-dynamic", "-dcx", "probe.smv"]
    path = d / (key + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            w = Path(tmp)
            for name, data in y.items():
                (w / name).write_bytes(data)
            calls = [run(a, w, "before"), run(c, w, "after")]
            require(all(t["code"] == 0 for t in calls), (key, calls))
            (w / "probe.smv").write_bytes(probe(lambda n: (w / n).read_bytes(), key)[0])
            dump(w / "calls.json", [*calls, run(q, w, "test")])
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for p in w.iterdir():
                    z.write(p, p.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(z.namelist()) == len(set(z.namelist())) and z.testzip() is None, key
        )
        require(all(z.read(n) == s for n, s in y.items()), key)
        checks = read(z.read("calls.json"))
        require(
            [x["cmd"] for x in checks] == [a, c, q]
            and all(x["code"] == 0 for x in checks[:2]),
            key,
        )
        p, props = probe(z.read, key)
        require(p == z.read("probe.smv"), key)
        log = z.read("test.log")
        result = [sha(z.read("before.smv")), sha(z.read("after.smv")), sha(log)]
        try:
            require(checks[2]["code"] == 0, str(checks[2]["code"]))
            answers, _ = parse(log.decode(), {"properties": props})
            return [key, "".join(str(int(answers[n])) for n in props), *result]
        except (KeyError, ValueError) as err:
            return [key, None, str(err), *result]


def score(rows, ref, pilot):
    registry = V / "v273" / "answers.jsonl"
    h, *prior = registry.read_bytes().splitlines()
    require(read(h)["pin"] == PIN, "previous")
    old = {k: ans for k, _, *ans in map(read, prior)}
    expected = {f"{k}-{i}": (k, i) for k in ref for i in range(len(ref[k]["expected"]))}
    require(
        len(rows) == len(expected) and {r[0] for r in rows} == expected.keys(),
        "coverage",
    )
    counter = Counter()
    unknown = []
    changed = []
    for name, answer, *_ in rows:
        if answer is None:
            unknown.append(name)
            continue
        k, i = expected[name]
        require(len(answer) == 30 and set(answer) <= {"0", "1"}, name)
        if answer[:14] != old[k][i] or answer[:14] != "".join(
            str(int(bit)) for bit in ref[k]["expected"][i]
        ):
            changed.append(name)
        counter["judged"] += 1
        counter["json" if i % 2 else "cli"] += 1
        for prefix, base in [("selected", 0), ("all", 15)]:
            for tag, offset, index in [("saved", 4, 13), ("sent", 9, 14)]:
                x, y, branch = answer[base + offset : base + offset + 3]
                initial = answer[base + index]
                require(branch <= initial <= min(x, y), (name, prefix, tag))
                for what, bit in zip(
                    ("both", "initial", "branch"),
                    (min(x, y), initial, branch),
                    strict=True,
                ):
                    counter[f"{prefix}_{tag}_{what}"] += int(bit)
    if pilot:
        require(not changed and not unknown, "pilot")
    return {"counts": dict(counter), "unknown": unknown, "changed": changed}


def main(d, old, b, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(frozen(ref)) == PIN, "panel")
    if pilot:
        ref = {
            k: ref[k]
            for k in ("AA-all-0", "SK-success-0", "RAK-failure-1", "RAR-failure-1")
        }
    if not audit:
        d.mkdir()

    def stamp():
        return [sha(t.read_bytes()) for t in [old, b, Path(shutil.which("NuSMV"))]]

    meta = stamp()
    jobs = [(k, i) for k in sorted(ref) for i in range(len(ref[k]["expected"]))]
    with ThreadPoolExecutor(10) as pool:
        rows = list(pool.map(lambda t: one(d, old, b, *t, ref[t[0]], audit), jobs))
    require(
        stamp() == meta and {r[0] for r in rows} == {p.stem for p in d.glob("*.zip")},
        "files",
    )
    out = {"tools": meta, "pin": PIN, "rows": rows}
    summary = score(rows, ref, pilot)
    for k, v in [("results", out), ("summary", summary)]:
        path = d / (k + ".json")
        if not audit:
            dump(path, v)
        require(read(path.read_bytes()) == v, k)
    print(summary["counts"], len(summary["unknown"]), len(summary["changed"]))


if __name__ == "__main__":
    main(
        *(Path(p).resolve() for p in sys.argv[1:4]),
        "--pilot" in sys.argv,
        "--audit" in sys.argv,
    )
