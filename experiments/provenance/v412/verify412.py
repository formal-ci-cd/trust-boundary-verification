"""Compare opt-in delivery formulas with the collision-free study and the unmodified full model."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / d) for d in ("v411", "v353")]
from public353 import dump, run
from trial411 import SOLVER, cases, encode, need, read, sha
from trial411 import check as check411


def wanted(k, prior):
    result = {}
    rights = k.split("-")[2]
    for at in ("saved", "sent"):

        def get(tag, at=at):
            return bool(prior[at + "_" + tag])

        routes = {
            p
            for name, p in zip(("success", "failure"), rights, strict=True)
            if get(name)
        }
        # Only this single-object experiment: a failing download remains an alternative
        # whenever the sender can finish and step outcomes were not fixed.
        gain = "w" in routes
        plain = "r" in routes
        base = "no_delivery_object_0_" + at
        result[base] = True
        for name, v in {
            "gain": gain,
            "plain": plain,
            "missing": get("none"),
            "both_received": get("write_read"),
            "gain_missing": get("write_none"),
            "plain_missing": plain and k.endswith("-variable"),
            "three": get("triple") and gain and plain,
            "stuck": False,
        }.items():
            result[base + "_entry_" + name] = v
    return result


def group_data(group):
    doc = read((D.parent / "v411" / (group + ".json")).read_bytes())
    check411(doc, group)
    table = {
        k: (y, wanted(k, doc["rows"][k]["answers"]), doc["rows"][k])
        for k, y, _ in cases()
        if k in doc["rows"]
    }
    need(table.keys() == doc["rows"].keys(), "cohort")
    return table


def one(d, b, k, sample, audit):
    y, want, prior = sample
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)
        cfg = {**read(y["settings.json"]), "classify_receipts": True}
        (d / "alt.json").write_bytes(encode(cfg))

    def call(cmd, tag):
        path = d / (tag + ".json")
        if not audit:
            dump(path, run(cmd, d, tag))
        r = read(path.read_bytes())
        need(r["cmd"] == cmd and r["code"] == 0, (k, tag, r))

    def compile_model(tag, scenario, *flags):
        name = tag + ".smv"
        call(
            [
                str(b),
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                scenario,
                "--output",
                name,
                *flags,
            ],
            tag,
        )
        return (d / name).read_bytes(), (d / (name + ".map.json")).read_bytes()

    raw, meta = compile_model("base", "settings.json")
    need(sha(raw) == prior["model"] and sha(meta) == prior["map"], "old model")
    new, m = compile_model("opt", "settings.json", "--classify-receipts")
    need((new, m) == compile_model("config", "alt.json"), "scenario")
    filtered = b"".join(
        line
        for line in new.splitlines(keepends=True)
        if not line.startswith(
            (b"  delivery_object_", b"CTLSPEC NAME no_delivery_object_")
        )
    )
    need(
        filtered == raw and all((d / n).read_bytes() == v for n, v in y.items()),
        "non-interference",
    )
    old = read(meta)
    model = read(m)
    need(
        all(
            old[f] == model[f]
            for f in (
                "primary_property",
                "object_receipts",
                "ir",
                "variables",
                "objects",
                "run_pair",
            )
        ),
        "binding",
    )
    props = model["properties"]
    need(
        set(props) - set(old["properties"]) == want.keys() and len(want) == 18,
        "properties",
    )
    call(
        [
            str(b),
            "verify",
            "opt.smv",
            "--job-order",
            "--monolithic",
            "--log",
            "report.log",
            "--timeout",
            "180",
        ],
        "check",
    )
    r = read((d / "check.log").read_bytes())
    log = (d / "report.log").read_bytes()
    need(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and b"No deadlock state exists" in log,
        "domain",
    )
    vals = {row["expression"]: row["value"] for row in r["properties"]}
    need(
        len(vals) == len(props) == len(r["properties"])
        and set(vals) == set(props.values()),
        "labels",
    )
    answers = {n: not vals[props[n]] for n in want}
    for n, v in prior["answers"].items():
        if n.startswith("no_"):
            need(vals[props[n]] is (not v), n)
    return k, {
        "model": sha(new),
        "map": sha(m),
        "log": sha(log),
        "answers": answers,
        "filtered": sha(filtered),
    }


def check(out, group):
    samples = group_data(group)
    need(out["rows"].keys() == samples.keys() and out["tools"] == tools_pin(), "cohort")
    for k, row in out["rows"].items():
        _, want, prior = samples[k]
        need(encode(row["answers"]) == encode(want), (k, row["answers"], want))
        need(
            row["filtered"] == prior["model"]
            and row["model"] != row["filtered"]
            and all(len(bytes.fromhex(row[n])) == 32 for n in ("model", "map", "log")),
            "hashes",
        )
    print(group, len(samples), flush=True)


def tools_pin():
    return [(D / "compiler.sha256").read_text().strip(), SOLVER]


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == tools_pin() and group in ("pilot", "rest"), "pin")
    if group == "rest":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()
    data = group_data(group)

    def trial(k):
        return one(d / k, b, k, data[k], audit)

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(trial, sorted(data)))
    out = {"tools": tools(), "rows": rows}
    path = d / "results.json"
    if not audit:
        dump(path, out)
    need(read(path.read_bytes()) == out, "readback")
    check(out, group)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        rows = []
        for group in ("pilot", "rest"):
            doc = read((D / (group + ".json")).read_bytes())
            check(doc, group)
            rows.extend(row["answers"] for row in doc["rows"].values())
        print({n: sum(r[n] for r in rows) for n in rows[0]})
