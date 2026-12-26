"""Re-execute the paired CLI and identify the concrete generation at the write-side receipt."""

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
sys.path[:0] = [str(D.parent / n) for n in ("v444", "v427", "v433")]
from replay427 import normalize, replay
from trial433 import dump, read, require, run_process, sha
from trial444 import PINS, design, trial

TOOLS = [(D / "compiler.sha256").read_text().strip(), PINS[1]]
NAME = "no_pr_artifact_boundary"
PILOT = {f"free-RR-{b}11-{g}rw-{t}" for b in "01" for g in ("SF", "AF") for t in "0u"}
MODES = ("answers", "normal", "ag")


def sample(group):
    require(group in ("pilot", "rest"), "group")
    out = {}
    for stage in ("pilot", "rest"):
        prior = read(gzip.decompress((D.parent / f"v444/{stage}.json.gz").read_bytes()))
        trial.check(prior, stage, design=design, pins=PINS)
        for k, (y, forecast) in trial.panel(stage, design).items():
            if (k in PILOT) != (group == "pilot"):
                continue
            r = prior["rows"][k]
            out[k] = (
                stage,
                r["model"],
                r["map"],
                dict(zip(sorted(forecast), (v == "1" for v in r["bits"]), strict=True)),
            )
    require(len(out) == (8 if group == "pilot" else 760), "count")
    return out


def proof(d, raw, m, frames, k):
    xs, us, _ = normalize(frames, m)

    def first(n, v="TRUE"):
        return next((i for i, s in enumerate(xs) if s[n] == v), None)

    def step(j, n, outcome="success"):
        return first(f"outcome_j{j}_s{n}", "v" + outcome.encode().hex())

    jobs = m["ir"]["jobs"]
    candidates = []
    for r in m["object_receipts"]:
        j = r["job"]
        [o] = [v for v in m["objects"] if v["id"] == r["object"]]
        i = o["job"]
        if jobs[j]["permissions"]["contents"] != "write":
            continue
        if (
            jobs[i]["permissions"]["contents"] == "write"
            and xs[0]["send_write_tokens"] == "TRUE"
        ):
            continue
        t = first(r["received"] + "_pr_restored")
        if t is not None:
            candidates.append((t, i, j, o, r))
    [(t, i, j, o, r)] = candidates
    n = o["id"]
    start = first(n)
    require(
        o["name"] == "report"
        and jobs[j]["run"] == 1
        and jobs[i]["run"] == 0
        and o["step"] == 1
        and r["step"] == 0,
        (k, "origin"),
    )
    require(
        0 < start < t == len(xs) - 1
        and step(i, 1) == start
        and step(j, 0) == t
        and first(r["received"]) == first(r["untrusted"]) == t
        and xs[0]["fork_r0"] == "TRUE",
        (k, "receipt"),
    )
    require(
        all(s[n] == s[n + "_untrusted"] == "TRUE" for s in xs[start : t + 1])
        and us[t - 1]["actor"] == str(j + 1)
        and us[start - 1]["actor"] == str(i + 1),
        (k, "lifetime"),
    )
    opposite = 1 - i
    rr = None
    if k in PILOT:
        ds = [first(f"artifact_pending_j{a}_s1") for a in range(2)]
        failed = step(opposite, 1, "failure")
        require(
            0 < min(ds) < max(ds) < start < failed < t
            and first(f"object_{opposite}") is None
            and xs[failed][f"pc_j{opposite}"] == "failed"
            and us[failed - 1]["actor"] == str(opposite + 1),
            (k, "overlap"),
        )
        rr = ds + [start, failed, t]
    with TemporaryDirectory(dir=d) as temp:
        w = Path(temp)
        (w / "pair.smv").write_bytes(raw)
        xml, log, *_ = replay(w, xs, us, False)
    return {
        "from": i,
        "to": j,
        "save": start,
        "take": t,
        "overlap": rr,
        "xml": xml,
        "replay_log": log,
    }


def one(work, prior, b, item):
    k, (stage, model, mapping, expect) = item
    src = prior / stage / k
    d = work / k
    d.mkdir()
    raw = (src / "pair.smv").read_bytes()
    meta = (src / "pair.smv.map.json").read_bytes()
    require([sha(raw), sha(meta)] == [model, mapping], k)
    (d / "pair.smv").write_bytes(raw)
    (d / "pair.smv.map.json").write_bytes(meta)
    m = read(meta)
    rows = {}
    for mode in MODES:
        tags = sorted(expect) if mode == "answers" else [NAME]
        args = [
            str(b),
            "verify",
            "pair.smv",
            "--timeout",
            "180",
            "--job-order",
            "--monolithic",
            "--log",
            mode + ".log",
        ]
        if mode == "answers":
            args += ["--answers-only"]
        if mode == "ag":
            args += ["--ag-only"]
        args += [arg for name in tags for arg in ("--property", name)]
        log = d / (mode + ".json")
        rec = run_process(args, d, log, limit=210)
        dump(d / (mode + "-call.json"), rec)
        report = read(log.read_bytes())
        require(
            rec["exit"] == 0
            and not rec["timeout"]
            and report["status"] == "completed-with-unknown-coverage"
            and report["initial_states_nonempty"]
            is report["ctl_initial_states_nonempty"]
            is True,
            (k, mode, report["status"]),
        )
        props = {name: m["properties"][name] for name in tags}
        require(
            report["selected_properties"] == props
            and report.get("answers_only", False) == (mode == "answers"),
            k,
        )
        actual = {q["expression"]: q["value"] for q in report["properties"]}
        require(
            len(actual) == len(props) == len(report["properties"])
            and all(type(actual[e]) is bool for e in props.values()),
            k,
        )
        bits = "".join("0" if actual[props[name]] else "1" for name in tags)
        ws = report["witnesses"]
        require(len(ws) == (0 if mode == "answers" else bits.count("1")), (k, "traces"))
        require(
            (report.get("ag_inputs_replayed") is True) == (mode == "ag" and bool(ws)), k
        )
        path = None
        if ws:
            require(ws[0]["property"] == props[NAME], k)
            path = proof(d, raw, m, ws[0]["states"], k)
        rows[mode] = [bits, rec["log"], path]
    return k, rows


def check(g, doc):
    ref = sample(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == ref.keys(), "coverage")
    totals = Counter()
    for k, row in doc["rows"].items():
        exp = ref[k][-1]
        require(set(row) == set(MODES), "modes")
        for mode, (bits, h, path) in row.items():
            tags = sorted(exp) if mode == "answers" else [NAME]
            require(
                bits == "".join(str(int(exp[n])) for n in tags)
                and len(bytes.fromhex(h)) == 32,
                (k, mode),
            )
            require((path is not None) == (mode != "answers" and exp[NAME]), k)
            totals[mode + "_answers"] += len(bits)
            if path:
                require(
                    0 < path["save"] < path["take"]
                    and path["from"] in (0, 1)
                    and path["to"] in (2, 3)
                    and all(
                        len(bytes.fromhex(path[n])) == 32 for n in ["replay_log", "xml"]
                    ),
                    k,
                )
                if k in PILOT:
                    a, b, s, f, t = path["overlap"]
                    require(
                        0 < min(a, b) < max(a, b) < s < f < t
                        and [s, t] == [path["save"], path["take"]],
                        k,
                    )
                else:
                    require(path["overlap"] is None, k)
                totals[mode + "_paths"] += 1
                totals[mode + "_steps"] += path["take"]
        if exp[NAME]:
            n, a = row["normal"][2], row["ag"][2]
            totals["different_origins"] += n["from"] != a["from"]
            totals["different_xml"] += n["xml"] != a["xml"]
    print(g, dict(totals), flush=True)
    return totals


def run(root, prior, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    if g == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / g
    d.mkdir()
    with ProcessPoolExecutor(8) as pool:
        rows = dict(
            pool.map(one, repeat(d), repeat(prior), repeat(b), sample(g).items())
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
        run(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            Path(sys.argv[3]).resolve(),
            sys.argv[4],
        )
