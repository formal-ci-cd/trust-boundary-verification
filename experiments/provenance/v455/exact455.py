"""Check all 8 exact subsets at each actual entry. No additional VAR or TRANS."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v452", "v433", "v444")]
import design452 as design
import trial433 as ctl
from trial433 import dump, read, require, run_process, sha
from trial444 import PINS

PIN = "c87c20706a41226ba1c6f9e1ef56563c5ea80b560d63e6c1b77b8b375cf61e81"
SOLVER = PINS[1]
EXAMPLES = {
    "v431": {"NZp-000-SF-rr-0", "NZp-000-SZ-rr-0"},
    "v442": {"free-NR-001-SFrw-0", "free-NR-101-SFrw-0"},
}


def expressions(count):
    result = {}
    for i in range(count):
        prefix = f"delivery_object_{i}"
        for at in ("saved", "sent"):
            entry = f"{prefix}_{at}"
            for n in range(8):
                term = entry
                for j, end in enumerate(("gain", "plain", "missing")):
                    ef = f"EF {prefix}_{end}"
                    term = f"({term} & {ef if n & (1 << j) else '!(' + ef + ')'})"
                result[f"{i}.{at}.{n}"] = f"AG !(!{entry} & EX {term})"
    return result


def bits(data):
    return "".join(r[n] for r in data for n in ("saved", "sent"))


@lru_cache(maxsize=1)
def registry():
    raw = (design.D / "expected.json").read_bytes()
    require(sha(raw) == PIN and read(raw) == design.snapshot(), "forecast")
    forecast = read(raw)
    result = {}
    for family, old, tools in [("v431", "v433", ctl.PINS), ("v442", "v444", PINS)]:
        model = design.GROUPS[family]
        reg = {}
        for g in ("pilot", "rest"):
            doc = read(
                gzip.decompress((D.parent / old / (g + ".json.gz")).read_bytes())
            )
            ctl.check(doc, g, design=model, pins=tools)
            for key, r in doc["rows"].items():
                require(key not in reg and "unknown" not in r, key)
                reg[key] = (g, r)
        require(reg.keys() == forecast[family].keys(), family)
        for key, (stage, row) in reg.items():
            count = len(forecast[family][key])
            label = family + "/" + key
            pilot = stage == "pilot" or key in EXAMPLES[family]
            result[label] = (
                pilot,
                (family, stage, key, row["model"], row["inputs"], count),
                bits(forecast[family][key]),
            )
    return result


def panel(g):
    require(g in ("pilot", "rest"), g)
    return {
        k: (item, expected)
        for k, (pilot, item, expected) in registry().items()
        if pilot == (g == "pilot")
    }


def one(work, roots, item):
    family, g, k, model, inputs, count = item
    label = family + "/" + k
    src = roots[family] / g / k
    smv = (src / "pair.smv").read_bytes()
    require(
        sha(smv) == model
        and sha(
            design.encode(
                {
                    n: sha((src / n).read_bytes())
                    for n in ("source.yml", "reader.yml", "settings.json")
                }
            )
        )
        == inputs,
        label,
    )
    core, mark, specs = smv.partition(b"CTLSPEC NAME ")
    require(
        mark
        and all(
            s.startswith(mark) and s.endswith(b";") for s in (mark + specs).splitlines()
        ),
        "split",
    )
    props = expressions(count)
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {q};\n".encode() for q in props.values())
    )
    with TemporaryDirectory(dir=work) as temp:
        d = Path(temp)
        (d / "probe.smv").write_bytes(probe)
        log = d / "raw.log"
        rec = run_process(
            ["NuSMV", "-ctt", "-mono", "-dcx", "probe.smv"], d, log, limit=180
        )
        require(
            not rec["timeout"]
            and not rec["exit"]
            and rec["log"] == sha(log.read_bytes()),
            (label, rec),
        )
        try:
            ans, _ = ctl.parse(log.read_text(), {"properties": props})
        except (KeyError, ValueError) as err:
            raise ValueError(
                (
                    label,
                    next(
                        t
                        for t in log.read_text().splitlines()
                        if t.startswith("-- specification AG ")
                    ),
                    next(iter(props.values())),
                )
            ) from err
        return label, [
            model,
            sha(probe),
            rec["log"],
            "".join(str(int(ans[n])) for n in props),
        ]


def check(g, doc):
    ref = panel(g)
    require(
        doc["registration"] == PIN
        and doc["solver"] == SOLVER
        and doc["rows"].keys() == ref.keys(),
        "keys",
    )
    counts = Counter()
    issues = []
    for label, (model, probe, log, got) in doc["rows"].items():
        item, expected = ref[label]
        require(
            model == item[3]
            and set(got) <= {"0", "1"}
            and len(got) == len(expected)
            and all(len(bytes.fromhex(p)) == 32 for p in (probe, log)),
            label,
        )
        counts[item[0] + "_settings"] += 1
        counts[item[0] + "_answers"] += len(got)
        if got != expected:
            issues.append((label, got, expected))
            counts["different"] += sum(
                a != b for a, b in zip(got, expected, strict=True)
            )
    print(g, counts, issues[:2], flush=True)
    return counts


def run(work, serial, parallel, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == SOLVER, "solver")
    if g == "rest":
        require(
            not check("pilot", read((work / "pilot/results.json").read_bytes()))[
                "different"
            ],
            "pilot",
        )
    d = work / g
    d.mkdir()
    roots = {"v431": serial, "v442": parallel}
    with ProcessPoolExecutor(10) as pool:
        rows = dict(
            pool.map(
                one, repeat(d), repeat(roots), (item for item, _ in panel(g).values())
            )
        )
    doc = {"registration": PIN, "solver": SOLVER, "rows": rows}
    dump(d / "results.json", doc)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (
                    check(g, read(gzip.decompress((D / f"{g}.json.gz").read_bytes())))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
    else:
        run(*(Path(p) for p in sys.argv[1:-1]), sys.argv[-1])
