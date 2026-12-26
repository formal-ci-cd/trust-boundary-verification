"""Hold v444 state transitions fixed, change only the CTL queries, and compare three contracts."""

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
sys.path[:0] = [str(D.parent / v) for v in ("v445", "v444", "v433", "v442")]
import design442
import design445 as design
from trial433 import dump, read, require, run_process, sha
from trial444 import PINS, trial

PIN = "090bab962f17ecfe36194d2160f959120daf2514e5ff7ee3cffb001c8b92049d"


def parse(s):
    # Exact tree for the registered fragment. EX (a & b) and (EX a) & b are distinct.
    tokens = re.findall(r"[a-zA-Z_]\w*|[!()&=]|\S", s)
    tokens.reverse()

    def expr(level=0):
        t = tokens.pop()
        if t == "(":
            v = expr()
            require(tokens.pop() == ")", s)
        elif t in ("EX", "AG", "!"):
            v = (t, expr(3))
        else:
            require(re.fullmatch("[a-zA-Z_]\\w*", t), s)
            v = t
        while tokens:
            p = {"&": 1, "=": 2}.get(tokens[-1], 0)
            if p <= level:
                break
            v = (tokens.pop(), v, expr(p))
        return v

    result = expr()
    require(not tokens, s)
    return result


def panel(group):
    require(group in ("pilot", "rest"), "group")
    raw = (design.D / "expected.json").read_bytes()
    require(sha(raw) == PIN and read(raw) == design.snapshot(), "registration")
    rows = {}
    for stage in ("pilot", "rest"):
        prior = read(gzip.decompress((D.parent / f"v444/{stage}.json.gz").read_bytes()))
        trial.check(prior, stage, design=design442, pins=PINS)
        for k, item in prior["rows"].items():
            require(k not in rows and "unknown" not in item, "prior")
            rows[k] = (stage, item)
    out = {}
    for a in design.settings():
        k = design.key(*a)
        if (k in design.PILOT) != (group == "pilot"):
            continue
        stage, r = rows[k]
        q = design.formulas(*a)
        for i in (0, 1):
            premise = q[f"no_j{i}_failure_loss"].split(" & EX ", 1)[0] + ")"
            q[f"no_j{i}_start"] = premise
        require(len(q) == len(set(map(parse, q.values()))) == 6, k)
        starts = {
            f"no_j{i}_start": a[0] == "free" or a[0][1] == "ab"[i] for i in (0, 1)
        }
        expected = {
            v: {**design.predict(*a, variant=v), **starts} for v in design.VARIANTS
        }
        out[k] = ((stage, k, r["model"], r["inputs"], q), expected)
    return out


def one(work, prior, item):
    stage, k, pin, inputs, props = item
    src = prior / stage / k
    raw = (src / "pair.smv").read_bytes()
    require(
        sha(raw) == pin
        and sha(
            design.encode(
                {
                    n: sha((src / n).read_bytes())
                    for n in ("source.yml", "reader.yml", "settings.json")
                }
            )
        )
        == inputs,
        k,
    )
    core, mark, end = raw.partition(b"CTLSPEC NAME ")
    require(
        mark
        and all(
            s.startswith(mark) and s.endswith(b";") for s in (mark + end).splitlines()
        ),
        k,
    )
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {e};\n".encode() for e in props.values())
    )
    with TemporaryDirectory(dir=work) as path:
        d = Path(path)
        (d / "probe.smv").write_bytes(probe)
        log = d / "out.log"
        rec = run_process(
            ["NuSMV", "-ctt", "-dcx", "-mono", "probe.smv"], d, log, limit=120
        )
        text = log.read_text()
        require(
            not rec["timeout"]
            and rec["exit"] == 0
            and rec["log"] == sha(log.read_bytes()),
            (k, rec, text[-200:]),
        )
        expressions = re.findall(
            r"(?m)^-- specification (.*?) is (?:true|false)$", text
        )
        names = {parse(e): e for e in expressions}
        require(
            len(expressions) == len(names) == 7 and "FALSE" in names, (k, expressions)
        )
        observed = {n: names[parse(e)].strip() for n, e in props.items()}
        answers, _ = trial.parse(text, {"properties": observed})
        return k, {
            "source": pin,
            "inputs": inputs,
            "probe": sha(probe),
            "expressions": observed,
            "log": rec["log"],
            "answers": answers,
        }


def check(group, doc):
    ref = panel(group)
    require(
        doc["rows"].keys() == ref.keys()
        and doc["solver"] == PINS[1]
        and doc["registration"] == PIN,
        "coverage",
    )
    totals = Counter()
    for k, r in doc["rows"].items():
        (_, _, pin, inputs, props), expect = ref[k]
        require(
            pin == r["source"]
            and inputs == r["inputs"]
            and len(bytes.fromhex(r["probe"])) == len(bytes.fromhex(r["log"])) == 32,
            k,
        )
        require(
            {n: parse(v) for n, v in r["expressions"].items()}
            == {n: parse(v) for n, v in props.items()},
            k,
        )
        got = r["answers"]
        require(
            got.keys() == props.keys() and all(type(v) is bool for v in got.values()), k
        )
        for v, want in expect.items():
            totals[v + "_settings_diff"] += got != want
            totals[v + "_cells_diff"] += sum(got[n] != want[n] for n in want)
        for i, m in enumerate(k.split("-")[1]):
            start = got[f"no_j{i}_start"]
            loss, keep = (got[f"no_j{i}_failure_{t}"] for t in ("loss", "keep"))
            require(start or not (loss or keep), k)
            kind = (
                ("both" if keep else "loss")
                if loss
                else ("keep" if keep else "no_failure" if start else "no_start")
            )
            totals[m + "_" + kind] += 1
        totals["settings"] += 1
    print(group, dict(totals), flush=True)
    return totals


def main(work, prior, group):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if group == "rest":
        require(
            not check("pilot", read((work / "pilot/results.json").read_bytes()))[
                "main_cells_diff"
            ],
            "pilot",
        )
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    d = work / group
    d.mkdir()
    ref = panel(group)
    with ProcessPoolExecutor(8) as pool:
        rows = dict(
            pool.map(one, repeat(d), repeat(prior), (item for item, _ in ref.values()))
        )
    doc = {"rows": rows, "solver": PINS[1], "registration": PIN}
    dump(d / "results.json", doc)
    check(group, doc)


if __name__ == "__main__":
    require(parse("EX (x & y)") != parse("(EX x) & y"), "grouping")
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    else:
        print(
            sum(
                (
                    check(g, read(gzip.decompress((D / f"{g}.json.gz").read_bytes())))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
