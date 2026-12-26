"""Recheck each save-entry mask on original transitions with a count of other pending uploads."""

import gzip
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v470", "v468", "v504", "v467")]
from archive470 import measured
from inputs468 import at, encode, inputs, sha
from measure467 import TOOLS as PINS
from measure467 import read, require, run_process
from pairs468 import pairs
from trial470 import signature

TOOLS = ["0e7e8d5a551859349c2c299f71662b6aecbfab6fd81154c1b4533b4239b50b63", PINS[1]]
PAIR = tuple(pairs("split"))
AXES = tuple(product(range(4), range(8), range(4)))


def groups(g):
    require(g in ("pilot", "rest"), g)
    return [
        PAIR[i : i + 120]
        for i in range(0, len(PAIR), 120)
        if (i == 0) == (g == "pilot")
    ]


def marginal(bits):
    require(len(bits) == 128 and set(bits) <= set("01"), "shape")
    return "".join("1" if "1" in bits[i : i + 4] else "0" for i in range(0, 128, 4))


def earlier(bits):
    return "".join(bits[i : i + 8] for i in range(3, 75, 18))


def sources():
    return {
        f.name: sha(f.read_bytes())
        for f in (
            D / "plan.md",
            Path(__file__),
            V / "v504/forecast504.py",
            V / "v468/inputs468.py",
            V / "v470/registration.json",
            V / "v470/pilot.json.gz",
            V / "v470/rest.json.gz",
        )
    }


def forecast(work):
    from forecast504 import predict

    answers, hashes, _ = measured()
    work.mkdir()
    catalog = sha256()
    predictions = sha256()
    diff = []
    with (
        (work / "forecast.gz").open("xb") as out,
        gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as f,
    ):
        for a, i in PAIR:
            args = at(i)
            require(
                args[2] == "1" and "R" in args[1] and (args[0] == 0) == (i < 256), i
            )
            sig = signature(inputs(*args))
            want = predict(*args)
            if marginal(want) != earlier(answers[i]):
                diff.append(i)
            row = encode([a, i, sig, hashes[i], want])
            catalog.update(encode([a, i, sig, hashes[i]]))
            predictions.update(row)
            f.write(row)
    reg = {
        "sources": sources(),
        "inputs": catalog.hexdigest(),
        "predictions": predictions.hexdigest(),
        "previous_differences": diff,
        "cases": len(PAIR),
        "tools": TOOLS,
    }
    with (work / "registry.json").open("xb") as out:
        out.write(encode(reg))
    print(len(PAIR), len(diff), predictions.hexdigest(), flush=True)


def forecast_rows(work):
    reg = read((D / "revision.json").read_bytes())
    old = read((D / "registry.json").read_bytes())
    require(
        reg
        == {
            **old,
            "sources": {**old["sources"], "measure505.py": sources()["measure505.py"]},
        },
        "original inputs and predictions",
    )
    blob = gzip.decompress((work / "forecast.gz").read_bytes())
    require(
        reg["tools"] == TOOLS
        and reg["sources"] == sources()
        and reg["predictions"] == sha(blob)
        and reg["cases"] == len(PAIR) == 65160,
        "registration",
    )
    catalog = sha256()
    result = {}
    for line, (a, i) in zip(blob.splitlines(), PAIR, strict=True):
        first, second, sig, pin, want = read(line)
        require((first, second) == (a, i) and len(want) == 128, i)
        catalog.update(encode([a, i, sig, pin]))
        result[i] = (sig, pin, want)
    require(reg["inputs"] == catalog.hexdigest(), "inputs")
    return result


@lru_cache(maxsize=16)
def queries(modes):
    defs = []
    spec = {}
    for j in range(4):
        names = [
            f"artifact_pending_j{i}_s1"
            for i, m in enumerate(modes)
            if m == "R" and i != j
        ]
        for n in range(4):
            terms = []
            for mask in product((False, True), repeat=len(names)):
                if sum(mask) == n:
                    terms.append(
                        "("
                        + (
                            " & ".join(
                                ("" if bit else "!") + v
                                for bit, v in zip(mask, names, strict=True)
                            )
                            or "TRUE"
                        )
                        + ")"
                    )
            expr = " | ".join(terms) or "FALSE"
            defs.append(f"  queued_{j}_{n} := {expr};")
    for j, mask, n in AXES:
        name = f"delivery_object_{j}"
        saved = name + "_saved"
        # NuSMV renders conjunctions as nested binary operators. Retain the full
        # expression equality check, including the position of every negation.
        body = f"({saved} & queued_{j}_{n})"
        for bit, suffix in enumerate(("gain", "plain", "missing")):
            term = f"EF {name}_{suffix}"
            if not mask & (1 << bit):
                term = f"!({term})"
            body = f"({body} & {term})"
        spec[f"probe_{j}_{mask}_{n}"] = f"AG !(!{saved} & EX {body})"
    trailer = (
        "DEFINE\n"
        + "\n".join(defs)
        + "\n"
        + "".join(f"CTLSPEC NAME {n} := {expr};\n" for n, expr in spec.items())
    )
    return trailer.encode(), spec


def trial(item):
    b, work, i, sig, pin = item
    args = at(i)
    y = inputs(*args)
    require(signature(y) == sig, i)
    with TemporaryDirectory(dir=work) as tmp:
        d = Path(tmp)
        for name, blob in y.items():
            (d / name).write_bytes(blob)
        cmd = [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ]
        c = run_process(cmd, d, d / "build.log")
        if c["exit"]:
            return [i, "compile", c["log"]]
        raw = (d / "pair.smv").read_bytes()
        meta = read((d / "pair.smv.map.json").read_bytes())
        require(
            sha(raw) == pin
            and [x["code"] for x in meta["ir"]["diagnostics"]]
            == ["cache-inventory-closed"],
            i,
        )
        require(
            {n for n in meta["variables"] if n.startswith("artifact_pending_")}
            == {f"artifact_pending_j{j}_s1" for j, x in enumerate(args[1]) if x == "R"},
            i,
        )
        core = b"".join(
            s
            for s in raw.splitlines(keepends=True)
            if not s.startswith(b"CTLSPEC NAME ")
        )
        require(
            b"CTLSPEC" not in core
            and b"queued_" not in core
            and raw.count(b"CTLSPEC NAME ") == len(meta["properties"]),
            i,
        )
        tail, props = queries(args[1])
        (d / "probe.smv").write_bytes(core + tail)
        (d / "probe.smv.map.json").write_bytes(
            encode({**meta, "properties": props, "primary_property": "probe_0_0_0"})
        )
        cmd = [
            str(b),
            "verify",
            "probe.smv",
            "--job-order",
            "--monolithic",
            "--answers-only",
            "--timeout",
            "180",
            "--log",
            "solver.log",
        ]
        obs = run_process(cmd, d, d / "call.log", limit=210)
        log = (d / "solver.log").read_bytes()
        if obs["exit"] or obs["timeout"]:
            return [
                i,
                "timeout" if obs["timeout"] else "exit",
                obs["log"],
                log[-300:].decode(errors="replace"),
            ]
        r = read((d / "call.log").read_bytes())
        require(
            r["status"] == "completed-with-unknown-coverage"
            and r["answers_only"]
            is r["initial_states_nonempty"]
            is r["ctl_initial_states_nonempty"]
            is True
            and not r["witnesses"]
            and b"No deadlock state exists" in log,
            i,
        )
        got = {x["expression"]: x["value"] for x in r["properties"]}
        require(
            len(got) == len(r["properties"]) == len(props) == 128
            and got.keys() == set(props.values())
            and all(type(v) is bool for v in got.values()),
            i,
        )
        bits = "".join(str(int(not got[e])) for e in props.values())
        return [
            i,
            "ok",
            bits,
            pin,
            sha(core + tail),
            obs["log"],
            sha(log),
            obs["elapsed_ms"],
            obs["rss_bytes"],
        ]


def validate(rows, block, ref):
    totals = Counter()
    issues = []
    for r, (_, i) in zip(rows, block, strict=True):
        require(r[0] == i, i)
        if r[1] != "ok":
            totals["unknown"] += 1
            issues.append(r)
            continue
        _, pin, want = ref[i]
        require(
            pin == r[3]
            and all(len(bytes.fromhex(h)) == 32 for h in r[3:7])
            and min(r[7:]) > 0
            and len(r[2]) == 128
            and set(r[2]) <= set("01"),
            i,
        )
        d = sum(a != b for a, b in zip(want, r[2], strict=True))
        if d:
            issues.append([i, want, r[2]])
        totals.update(complete=1, questions=128, different=d)
    return totals, issues


def run(work, b, g, workers, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS and 0 < workers <= 24, "tools")
    ref = forecast_rows(work)
    if g == "rest":
        old = read((work / "pilot/report.json").read_bytes())
        require(
            old["tools"] == TOOLS
            and old["counts"]["complete"] == 120
            and not old["issues"],
            "pilot",
        )
    stage = work / g
    if not audit:
        stage.mkdir(exist_ok=True)
    totals = Counter()
    issues = []
    hashes = []
    start = time.monotonic()
    packed = []
    with ProcessPoolExecutor(workers) as pool:
        for idx, block in enumerate(groups(g)):
            path = stage / f"{idx:03d}.json.gz"
            if not audit and not path.exists():
                tasks = ((b, stage, i, *ref[i][:2]) for _, i in block)
                batch = {
                    "rows": list(pool.map(trial, tasks)),
                    "tools": tools(),
                    "sources": sources(),
                }
                with path.open("xb") as f:
                    f.write(gzip.compress(encode(batch), mtime=0))
            data = path.read_bytes()
            hashes.append(sha(data))
            batch = read(gzip.decompress(data))
            require(batch["tools"] == TOOLS and batch["sources"] == sources(), idx)
            c, e = validate(batch["rows"], block, ref)
            totals.update(c)
            issues.extend(e)
            if e or idx % 20 == 0:
                print(
                    g,
                    idx,
                    round(time.monotonic() - start, 1),
                    dict(totals),
                    e[:1],
                    flush=True,
                )
            if c["unknown"]:
                raise ValueError((idx, "incomplete"))
            packed.extend([r[0], r[2], r[4]] for r in batch["rows"])
    doc = {
        "tools": tools(),
        "counts": dict(totals),
        "issues": issues,
        "hashes": hashes,
        "sources": sources(),
        "answers": sha(encode(packed)),
    }
    out = stage / "report.json"
    if not audit and not out.exists():
        with out.open("xb") as f:
            f.write(encode(doc))
        with (work / (g + ".json.gz")).open("xb") as f:
            f.write(gzip.compress(encode({"report": doc, "rows": packed}), mtime=0))
    require(
        read(out.read_bytes()) == doc
        and read(gzip.decompress((work / (g + ".json.gz")).read_bytes()))
        == {"report": doc, "rows": packed},
        g,
    )
    print(g, dict(totals), len(issues), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "register":
        forecast(Path(sys.argv[2]))
    else:
        work, b, g, w, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(work), Path(b).resolve(), g, int(w), bool(flags))
