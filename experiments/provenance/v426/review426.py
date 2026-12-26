"""Validate the CLI report against the individual property answers, including non-activation."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v411", "v413", "v418", "v353")]
from design411 import cases, encode, sha
from design413 import cases as doubles
from design418 import key, settings, source
from public353 import SOLVER, dump, read, require, run

PINS = [(D / "compiler.sha256").read_text().strip(), SOLVER]
ENDINGS = (
    "gain",
    "plain",
    "missing",
    "both_received",
    "gain_missing",
    "plain_missing",
    "three",
    "stuck",
)


def panel(stage):
    require(stage in ("pilot", "rest"), "group")
    sources = {
        412: {k: y for k, y, _ in cases()},
        413: {k: y for k, y, _ in doubles()},
        419: {key(a): source(*a) for a in settings()},
    }
    return {
        f"{v}-{k}": (sources[v][k], r, v)
        for v in sources
        for k, r in read((V / f"v{v}/{stage}.json").read_bytes())["rows"].items()
    }


def expected(m, results, initial):
    result = {}
    for obj in {r["object"] for r in m["object_receipts"]}:
        entries = {}
        for phase in ("saved", "sent"):
            name = f"no_delivery_{obj}_{phase}"
            active = results[name]
            data = {"reachable": active, "from_entry": None}
            flags = {k: results[name + "_entry_" + k] for k in ENDINGS}
            if active:
                data["from_entry"] = flags
                if initial:
                    data["both_from_same_initial"] = results[name + "_same_initial"]
            else:
                require(not any(flags.values()), "unreachable origin")
            entries[phase] = data
        result[obj] = entries
    return result


def invoke(d, b, sample, audit, partial):
    y, reference, v = sample
    if not audit:
        d.mkdir()
        for name, text in y.items():
            (d / name).write_bytes(text)

    def call(args, tag):
        cmd = [str(b), *args]
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        obs = read(p.read_bytes())
        require(obs["cmd"] == cmd and obs["code"] == 0, (d.name, tag, obs))

    extra = {
        412: ["--classify-receipts"],
        413: [],
        419: ["--compare-initial-outcomes"],
    }[v]
    call(
        [
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
            *extra,
        ],
        "build",
    )
    model = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    require(
        sha(model) == reference["model"]
        and sha(meta) == reference["map"]
        and all((d / n).read_bytes() == val for n, val in y.items()),
        (d.name, "changed"),
    )
    m = read(meta)
    args = [
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--timeout",
        "180",
        "--log",
    ]
    call([*args, "solver.log"], "full")
    r = read((d / "full.log").read_bytes())
    require(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True,
        "domain",
    )
    truth = {row["expression"]: row["value"] for row in r["properties"]}
    require(len(truth) == len(m["properties"]) == len(r["properties"]), "properties")
    answers = {n: not truth[e] for n, e in m["properties"].items()}
    require(
        all(answers[k] is bool(val) for k, val in reference["answers"].items()), "prior"
    )
    require(encode(r["deliveries"]) == encode(expected(m, answers, v == 419)), "report")
    if partial:
        name = "no_delivery_object_0_saved"
        call([*args, "part.log", "--property", name], "one")
        q = read((d / "one.log").read_bytes())
        require(
            q["status"] == r["status"]
            and "deliveries" not in q
            and "completions" not in q
            and q["properties"]
            == [{"expression": m["properties"][name], "value": not answers[name]}],
            "subset",
        )
    return {
        "model": sha(model),
        "map": sha(meta),
        "log": sha((d / "solver.log").read_bytes()),
        "deliveries": r["deliveries"],
        "partial": partial,
    }


def check(stage, doc):
    cohort = panel(stage)
    require(doc["rows"].keys() == cohort.keys() and doc["tools"] == PINS, "cohort")
    count = Counter()
    for k, r in doc["rows"].items():
        _, old, v = cohort[k]
        require(
            r["partial"] is (stage == "pilot")
            and r["map"] == old["map"]
            and r["model"] == old["model"]
            and len(bytes.fromhex(r["log"])) == 32,
            "hashes",
        )
        count.update(
            models=1, partial=int(r["partial"]), generations=len(r["deliveries"])
        )
        for obj, phases in r["deliveries"].items():
            require(set(phases) == {"saved", "sent"}, "phase")
            for n, p in phases.items():
                name = f"no_delivery_{obj}_{n}"
                flags = p["from_entry"]
                if p["reachable"]:
                    require(
                        set(flags) == set(ENDINGS)
                        and all(type(x) is bool for x in flags.values()),
                        "complete",
                    )
                    require(("both_from_same_initial" in p) == (v == 419), "initial")
                    count[n + "_missing"] += flags["missing"]
                    count[n + "_active"] += 1
                else:
                    require(
                        flags is None and "both_from_same_initial" not in p,
                        "no classification",
                    )
                    count[n + "_absent"] += 1
                for label, value in old["answers"].items():
                    if label == name:
                        require(p["reachable"] is bool(value), "origin")
                    if label.startswith(name + "_entry_"):
                        require(
                            (flags or {}).get(
                                label.removeprefix(name + "_entry_"), False
                            )
                            is bool(value),
                            "old answer",
                        )
                    if label == name + "_same_initial":
                        require(
                            p.get("both_from_same_initial", False) is bool(value),
                            "initial",
                        )
    print(stage, dict(count), flush=True)
    return count


def main(root, b, stage, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS, "tools")
    if stage == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / stage
    if not audit:
        d.mkdir()
    cohort = panel(stage)

    def work(k):
        return k, invoke(d / k, b, cohort[k], audit, stage == "pilot")

    with ThreadPoolExecutor(6) as pool:
        out = {"rows": dict(pool.map(work, sorted(cohort))), "tools": tools()}
    check(stage, out)
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "readback")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        print(
            sum(
                (
                    check(s, read((D / (s + ".json")).read_bytes()))
                    for s in ("pilot", "rest")
                ),
                Counter(),
            )
        )
