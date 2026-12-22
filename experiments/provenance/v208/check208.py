"""Compare outcomes of all terminating continuations at a chosen checkpoint."""

import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from endpoints import V, encode, files, registry, require, save, sha

sys.path[:0] = [str(V / "v193"), str(V / "v187")]
from evaluate import run
from runner import experiment, parse, read

PIN = "75f81f3d2120acafdbccadb73dcf2cf3c8d706f395f760a1d26b983b8ebc3bb0"


def probe(v, mode, fixed, m, smv):
    text, _, bindings = experiment(v, mode, fixed, m, smv)
    core = text.partition("CTLSPEC FALSE;")[0]
    n = len(v)
    r = {i: k.removeprefix("no_") for k, (i, _) in bindings.items()}
    ids = {i: oid for i, oid in bindings.values()}
    phase = [
        f"!artifact_pending_j{i}_s1"
        for i, k in enumerate(v)
        if mode == "two" and k in "RK"
    ]
    ready = [
        "pc_j0 = done",
        m["run_pair"]["artifact_queries"]["saves"][ids[0]],
        f"pc_j{n} = waiting",
    ]
    for i in range(1, n):
        ready += [f"pc_j{i} = s1", "!" + ids[i]]

    def ended(up):
        return " & ".join(
            f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in range(up)
        )

    defs = {
        "c": " & ".join(ready + phase),
        "d": ended(n) + f" & pc_j{n} = waiting",
        "end": ended(n + 1),
        "yes": "ep_end & pr_object_restored",
        "empty": "ep_end & !pr_object_restored",
        "initial": "ep_end & " + r[0],
        "other": "ep_end & (" + " | ".join(r[i] for i in range(1, n)) + ")",
        "vacant": "ep_end & !(" + " | ".join(ids.values()) + ")",
        "multiple": "ep_end & ("
        + " | ".join(f"({a} & {b})" for a, b in combinations(r.values(), 2))
        + ")",
        **{f"origin{i}": "ep_end & " + r[i] for i in range(n)},
    }
    core += "DEFINE\n" + "".join(f"  ep_{k} := ({v});\n" for k, v in defs.items())

    def possible(*goals, at="c"):
        expr = "ep_" + at
        for g in goals:
            step = "!(EF ep_" + g[1:] + ")" if g.startswith("!") else "EF ep_" + g
            expr = f"({expr} & {step})"
        return "AG !" + expr

    specs = {
        "at": possible(),
        "finish": possible("end"),
        "all_at_end": possible("d"),
        "no_completion": possible("!end"),
        **{k: possible(k) for k in ["vacant", "multiple", "initial", "other", "empty"]},
        "mixed": possible("yes", "empty"),
        "either": possible("initial", "other"),
        "all_three": possible("initial", "other", "empty"),
        "forced": possible("yes", "!empty"),
        "blocked": possible("empty", "!yes"),
        "still_mixed": possible("yes", "empty", at="d"),
        "still_either": possible("initial", "other", at="d"),
        **{f"origin{i}": possible(f"origin{i}") for i in range(n)},
    }
    return core + "CTLSPEC FALSE;\n" + "".join(
        f"CTLSPEC {s};\n" for s in specs.values()
    ), specs


def trial(d, b, key, mode, audit):
    ops, gate = key.split("-")
    src = files(ops, gate)
    name = key + "-" + mode
    dest = d / (name + ".zip")
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]
    if mode == "two":
        cmd.append("--split-artifact-overwrite")
    bits = "01" if set(ops) & set("RK") else "0"
    commands = {
        bit: ["NuSMV", "-dynamic", "-df", "-ctt", "-dcx", bit + ".smv"] for bit in bits
    }
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for n, data in src.items():
                (wd / n).write_bytes(data)
            calls = {"build": run(cmd, wd, "build")}
            if calls["build"]["code"] == 0:
                for bit in bits:
                    text, _ = probe(
                        ops,
                        mode,
                        int(bit),
                        read((wd / "pair.smv.map.json").read_bytes()),
                        (wd / "pair.smv").read_text(),
                    )
                    (wd / (bit + ".smv")).write_text(text)
                    calls[bit] = run(commands[bit], wd, bit)
            save(wd / "calls.json", calls)
            with zipfile.ZipFile(
                dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for p in wd.iterdir():
                    z.write(p, p.name)
    record = {"sha": sha(dest.read_bytes()), "unknown": {}, "answers": {}}
    with zipfile.ZipFile(dest) as z:
        require(
            len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == blob for n, blob in src.items()),
            "inputs",
        )
        calls = read(z.read("calls.json"))
        require(calls["build"]["cmd"] == cmd, "command")
        if calls["build"]["code"] != 0:
            record["unknown"] = {"0": "compile", "1": "compile"}
            return name, record
        model = z.read("pair.smv")
        record["model"] = sha(model)
        for bit in bits:
            text, props = probe(
                ops, mode, int(bit), read(z.read("pair.smv.map.json")), model.decode()
            )
            require(
                text.encode() == z.read(bit + ".smv")
                and calls[bit]["cmd"] == commands[bit],
                "query",
            )
            if calls[bit]["code"] != 0:
                record["unknown"][bit] = str(calls[bit]["code"])
                continue
            try:
                # "initial" is reserved by parse() for CTLSPEC FALSE.
                bound = {
                    ("first" if k == "initial" else k): v for k, v in props.items()
                }
                answers, _ = parse(z.read(bit + ".log").decode(), {"properties": bound})
                answers["initial"] = answers.pop("first")
            except (ValueError, KeyError) as ex:
                record["unknown"][bit] = repr(ex)
                continue
            record["answers"][bit] = answers
        if len(bits) == 1:
            gb = record["answers"] if "0" in record["answers"] else record["unknown"]
            gb["1"] = gb["0"]
    return name, record


def main(d, b, audit, pilot):
    ref = registry()
    require(sha(encode(ref)) == PIN, "plan")
    keys = ["NRK-success", "NN-failure", "NKKR-failure"] if pilot else sorted(ref)
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            pool.map(
                lambda item: trial(d, b, *item, audit),
                [(k, mode) for k in keys for mode in ("one", "two")],
            )
        )
    error = {}
    for name, r in rows.items():
        k, mode = name.rsplit("-", 1)
        for bit, a in r["answers"].items():
            expected = ref[k]["expected"][mode + bit]
            if a != expected:
                error[name + bit] = [p for p in expected if a.get(p) != expected[p]]
        for bit, ex in r["unknown"].items():
            error[name + bit] = ex
    p = d / "rows.json"
    if not audit:
        save(p, rows)
    require(read(p.read_bytes()) == rows, "audit")
    print(len(rows), "models", len(error), "discrepancies", list(error.items())[:5])


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
