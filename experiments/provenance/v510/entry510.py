"""Check continuations from a SAT-attested checkpoint, then stitch them on the original model."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v506", "v264", "v494", "v427")]
from panel506 import TOOLS, encode, read, registration, require, sample, sha
from replay427 import xml
from traces264 import complete_log, completion, frames, preserves
from trial494 import normalize, replay, run_process, verify

PROPS = {
    name: "AG !delivery_object_0_" + suffix
    for name, suffix in zip("GPM", ("gain", "plain", "missing"), strict=True)
}


def tasks(g):
    require(
        g in ("pilot", "rest")
        and registration() == read((V / "v506/expected.json").read_bytes()),
        "plan",
    )
    return {
        f"{k}-{mode}-{n}": (k, mode, n)
        for k in range(1, 7)
        if (k <= 2) == (g == "pilot")
        for mode, n in (("split", k), ("split", k - 1), ("bypass", k))
    }


def prefix(d, m, raw, n, k):
    (d / "all.smv").write_bytes(raw)
    us = [
        {"actor": str(j + 1), "operation_success": "TRUE", "cancel_job": "0"}
        for j in [*range(1, n + 1), 0]
        for _ in range(3)
    ]
    xs = [{} for _ in range(len(us) + 1)]
    xs[-1] = {"object_0": "TRUE"}
    seed = d / "prefix.xml"
    xml(seed, xs, us)
    cmd = d / "commands"
    cmd.write_bytes(completion("prefix"))
    log = d / "begin.log"
    obs = run_process(["NuSMV", "-int"], d, log, cmd, limit=120)
    require(not obs["exit"] and not obs["timeout"], log.read_text()[-230:])
    complete_log(log.read_text(), len(xs))
    ys, vs = frames((d / "prefix-full.xml").read_bytes(), m, True)
    preserves((xs, us), (ys, vs))
    require(
        ys[-2]["object_0"] == "FALSE"
        and all(ys[-1][q] == "TRUE" for q in ["object_0", "object_0_untrusted"])
        and all(ys[-1][f"pc_j{i}"] == "waiting" for i in (2 * k + 1, 2 * k + 2)),
        "first entry",
    )
    require(
        [ys[-1][f"artifact_pending_j{i}_s1"] == "TRUE" for i in range(1, 2 * k + 1)]
        == [i <= n for i in range(1, 2 * k + 1)],
        "pending",
    )
    return ys, vs


def restart(raw, m, state):
    variables = {n: v for n, v in m["variables"].items() if v["kind"] != "IVAR"}
    require(
        variables.keys() == state.keys()
        and all(re.fullmatch(r"[a-zA-Z0-9_-]+", x) for x in state.values()),
        "anchor",
    )
    core = []
    initial = []
    keys = set()
    for line in raw.decode().splitlines(keepends=True):
        if line.startswith("CTLSPEC NAME "):
            continue
        if line.startswith("INIT "):
            initial.append(line)
            continue
        match = re.fullmatch(r"  init\((\w+)\) := [^;]+;\n", line)
        if match:
            keys.add(match[1])
            continue
        core.append(line)
    stable = "".join(core)
    require(
        initial
        and "init(" not in stable
        and "CTLSPEC" not in stable
        and "INIT " not in stable
        and keys == {n for n, v in variables.items() if v["kind"] == "VAR"},
        "format",
    )
    require(stable.count("\nASSIGN\n") == 1, "assignment")
    assignments = "".join(f"INIT {n} = {value}\n" for n, value in sorted(state.items()))
    probe = stable.replace("\nASSIGN\n", "\n" + assignments + "ASSIGN\n")
    require(probe.replace(assignments, "") == stable, "transition preservation")
    return (
        probe + "".join(f"CTLSPEC NAME q_{n} := {v};\n" for n, v in PROPS.items())
    ).encode(), sha(stable.encode())


def task(root, src, b, k, mode, n):
    tag = f"{k}-{mode}-{n}"
    origin = src / f"{k}-{mode}"
    d = root / tag
    d.mkdir()
    y = sample(k, mode)
    require(all((origin / f).read_bytes() == s for f, s in y.items()), "source")
    meta = (origin / "pair.smv.map.json").read_bytes()
    raw = (origin / "pair.smv").read_bytes()
    m = read(meta)
    xs, us = prefix(d, m, raw, n, k)
    with TemporaryDirectory(dir=d) as temp:
        w = Path(temp)
        (w / "pair.smv").write_bytes(raw)
        cert = replay(w, xs, us, False)[:2]
    smv, core = restart(raw, m, xs[-1])
    props = {"q_" + a: q for a, q in PROPS.items()}
    updated = {**m, "primary_property": "q_G", "properties": props}
    (d / "pair.smv").write_bytes(smv)
    (d / "pair.smv.map.json").write_bytes(encode(updated))
    wanted = "G" if mode == "split" and n == k else "GM"
    obs = verify(d, b, updated, "pin", {"q_" + a: a not in wanted for a in PROPS}, 7200)
    row = {
        "model": sha(raw),
        "map": sha(meta),
        "prefix": cert,
        "prefix_length": len(us),
        "state": sha(encode(xs[-1])),
        "symbols": len(xs[-1]),
        "core": core,
        "probe": sha(smv),
        "verify": obs,
    }
    if "unknown" in obs:
        return row
    doc = read((d / "pin.json").read_bytes())
    evidence = {}
    for w in doc["witnesses"]:
        [kind] = [c for c, q in PROPS.items() if w["property"] == q]
        ys, vs, loops = normalize(w["states"], updated)
        require(not loops and xs[-1] == ys[0], (tag, kind))
        full = xs[:-1] + ys
        actions = us + vs
        with TemporaryDirectory(dir=d) as tmp:
            folder = Path(tmp)
            (folder / "pair.smv").write_bytes(raw)
            evidence[kind] = [len(actions), *replay(folder, full, actions, False)[:2]]
    require(set(evidence) == set(wanted), tag)
    row["joined"] = evidence
    return row


def check(g, doc):
    cohort = tasks(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == cohort.keys(), g)
    totals = Counter()
    for tag, r in doc["rows"].items():
        k, mode, n = cohort[tag]
        v = r["verify"]
        require(
            r["prefix_length"] == 3 * n + 3
            and r["symbols"] > 0
            and all(
                len(bytes.fromhex(r[key])) == 32
                for key in ["model", "map", "core", "probe", "state"]
            ),
            "point",
        )
        if "unknown" in v:
            require("joined" not in r and (v["exit"] or v["timeout"]), "unresolved")
            totals[v["unknown"]] += 1
            continue
        wanted = "G" if mode == "split" and n == k else "GM"
        require(
            v["answers"] == {expr: k0 not in wanted for k0, expr in PROPS.items()}
            and set(r["joined"]) == set(wanted),
            tag,
        )
        for c, (length, xmlhash, log) in r["joined"].items():
            require(
                length == r["prefix_length"] + v["paths"]["q_" + c][0]
                and len(bytes.fromhex(xmlhash)) == len(bytes.fromhex(log)) == 32,
                tag,
            )
            totals.update(paths=1, steps=length)
        totals.update(anchors=1, questions=3, absent=3 - len(wanted))
    print(g, totals, flush=True)
    return totals


def main(root, src, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        require(
            check("pilot", read((root / "pilot/results.json").read_bytes()))["anchors"]
            == 6,
            "pilot",
        )
    d = root / g
    d.mkdir()
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        todo = {
            pool.submit(task, d, src / g, b, *args): k for k, args in tasks(g).items()
        }
        for t in as_completed(todo):
            k = todo[t]
            r = rows[k] = t.result()
            print(k, r["verify"]["elapsed_ms"], list(r.get("joined", {})), flush=True)
    doc = {"tools": tools(), "rows": rows}
    with (d / "results.json").open("xb") as f:
        f.write(encode(doc))
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / f"{g}.json").read_bytes()))
    else:
        w, src, b, g = sys.argv[1:]
        main(Path(w), Path(src), Path(b).resolve(), g)
