"""Check old model identity, extra query bindings and decoded JSON against direct CTL and forecasts."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v455"))
import exact455 as direct
from exact455 import dump, read, require, run_process, sha

TOOLS = [(D / "compiler.sha256").read_text().strip(), direct.SOLVER]
LABELS = ("gain", "plain", "missing")


def reference(g):
    doc = read(gzip.decompress((direct.D / f"{g}.json.gz").read_bytes()))
    require(not direct.check(g, doc)["different"], "direct answers")
    return {k: (item, doc["rows"][k][-1]) for k, (item, _) in direct.panel(g).items()}


def enabled(code):
    return [
        [n for i, n in enumerate(LABELS) if mask & (1 << i)]
        for mask, v in enumerate(code)
        if v == "1"
    ]


def run_case(work, roots, b, item):
    family, g, k, model, inputs, count = item
    key = family + "/" + k
    old = roots[family] / g / k
    raw = (old / "pair.smv").read_bytes()
    oldmap = read((old / "pair.smv.map.json").read_bytes())
    require(sha(raw) == model, key)
    with TemporaryDirectory(dir=work) as folder:
        d = Path(folder)
        files = {}
        for n in ("source.yml", "reader.yml", "settings.json"):
            f = (old / n).read_bytes()
            (d / n).write_bytes(f)
            files[n] = sha(f)
        require(sha(direct.design.encode(files)) == inputs, "inputs")

        def invoke(args, name):
            log = d / (name + ".log")
            status = run_process([str(b), *args], d, log, limit=320)
            require(
                not status["timeout"]
                and status["exit"] == 0
                and sha(log.read_bytes()) == status["log"],
                (key, name, status, log.read_text()[-260:]),
            )
            return log.read_bytes()

        common = ["compile", "source.yml", "reader.yml", "--compare-initial-outcomes"]
        invoke(
            [
                *common,
                "--scenario",
                "settings.json",
                "--exact-receipt-outcomes",
                "--output",
                "current.smv",
            ],
            "compile",
        )
        smv = (d / "current.smv").read_bytes()
        m = read((d / "current.smv.map.json").read_bytes())
        projected = b"".join(
            l
            for l in smv.splitlines(keepends=True)
            if not (
                l.startswith(b"CTLSPEC NAME no_delivery_") and b"_entry_exact_" in l
            )
        )
        require(projected == raw, (key, "changed original"))
        extra = direct.expressions(count)
        allowed = {expr for n, expr in extra.items() if n[-1] in "123456"}
        ext = {
            n: v for n, v in m["properties"].items() if n not in oldmap["properties"]
        }
        require(
            len(ext) == 12 * count
            and set(ext.values()) == allowed
            and all(m["properties"][n] == e for n, e in oldmap["properties"].items()),
            "extension",
        )
        if key.split("/")[1] in direct.EXAMPLES[family]:
            sc = read((d / "settings.json").read_bytes())
            del sc["classify_receipts"]
            sc["exact_receipt_outcomes"] = True
            dump(d / "opt.json", sc)
            invoke(
                [*common, "--scenario", "opt.json", "--output", "from-scenario.smv"],
                "scenario",
            )
            require(
                (d / "from-scenario.smv").read_bytes() == smv
                and read((d / "from-scenario.smv.map.json").read_bytes())["properties"]
                == m["properties"],
                "settings",
            )
        data = invoke(
            [
                "verify",
                "current.smv",
                "--answers-only",
                "--job-order",
                "--monolithic",
                "--timeout",
                "300",
                "--log",
                "solver.log",
            ],
            "answers",
        )
        report = read(data)
        require(
            report["answers_only"] is True
            and report["witnesses"] == []
            and report["status"] == "completed-with-unknown-coverage"
            and report["initial_states_nonempty"]
            is report["ctl_initial_states_nonempty"]
            is True,
            key,
        )
        values = {r["expression"]: r["value"] for r in report["properties"]}
        require(
            len(values) == len(report["properties"]) == len(m["properties"])
            and all(type(v) is bool for v in values.values()),
            key,
        )
        out = ""
        for i in range(count):
            for phase in ("saved", "sent"):
                base = f"no_delivery_object_{i}_{phase}"
                hit = lambda suffix, base=base: (
                    not values[m["properties"][base + suffix]]
                )
                code = "".join(
                    "1"
                    if (
                        hit("_entry_stuck")
                        if j == 0
                        else hit("_entry_three")
                        if j == 7
                        else not values[extra[f"{i}.{phase}.{j}"]]
                    )
                    else "0"
                    for j in range(8)
                )
                observed = report["deliveries"][f"object_{i}"][phase]
                want = enabled(code)
                require(
                    observed["reachable"] == bool(want) == hit(""), (key, base, "entry")
                )
                if want:
                    require(
                        observed["from_entry"]["exact_endings"] == want
                        and observed["both_from_same_initial"] == hit("_same_initial"),
                        (key, base, want),
                    )
                else:
                    require(
                        observed["from_entry"] is None
                        and "both_from_same_initial" not in observed,
                        "unreached",
                    )
                out += code
        return key, [
            model,
            sha(smv),
            sha(data),
            sha((d / "solver.log").read_bytes()),
            len(values),
            out,
        ]


def check(g, doc):
    ref = reference(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == ref.keys(), "scope")
    totals = Counter()
    for k, (model, current, result, log, n, actual) in doc["rows"].items():
        (_, _, _, pin, _, count), want = ref[k]
        require(
            pin == model
            and current != model
            and all(len(bytes.fromhex(h)) == 32 for h in (current, result, log))
            and n >= 32 * count
            and actual == want,
            (k, "result"),
        )
        totals.update(
            settings=1,
            questions=n,
            added=12 * count,
            sets=count * 2,
            derived=len(actual),
        )
    print(g, totals, flush=True)
    return totals


def run(work, serial, parallel, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    if g == "rest":
        check("pilot", read((work / "pilot/results.json").read_bytes()))
    d = work / g
    d.mkdir()
    roots = {"v431": serial, "v442": parallel}
    with ProcessPoolExecutor(10) as pool:
        rows = dict(
            pool.map(
                run_case,
                repeat(d),
                repeat(roots),
                repeat(b),
                (item for item, _ in reference(g).values()),
            )
        )
    doc = {"tools": TOOLS, "rows": rows}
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
        run(*(Path(p).resolve() for p in sys.argv[1:-1]), sys.argv[-1])
