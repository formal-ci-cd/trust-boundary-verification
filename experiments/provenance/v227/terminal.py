"""Shorten the predicates only if the full original system certifies the same observations."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / i) for i in ("v214", "v216", "v194")]
from factor import parse_results, trial
from order216 import selected
from proof214 import (
    evaluate,
    jobs,
    larger,
    named,
    plan,
    prompt,
    read,
    record,
    require,
    sha,
)

LIMIT = 14400
KEYS = ("end227_proof", "end227_wrong")


def stimuli(m, original, labels):
    scope = m["ir"]["jobs"]
    receive = jobs(m)[3]
    senders = [i for i, j in enumerate(scope) if j["run"] == 0]
    require(len(senders) + 1 == len(scope) and scope[receive]["run"] == 1, "one reader")

    def done(i):
        return f"(pc_j{i} in {{done,failed,skipped,cancelled}})"

    earlier = " & ".join(done(i) for i in senders)
    code = f"""DEFINE
  end227_sender := ({earlier});
  end227_receiver := {done(receive)};
  end227_empty := (end227_receiver & !pr_object_restored);
  end227_proof := ((pc_j{receive} != waiting -> end227_sender)
       & (pr_object_restored -> end227_receiver)
       & (aux_end <-> (end227_sender & end227_receiver))
       & (aux_yes <-> pr_object_restored)
       & (aux_no <-> end227_empty));
  end227_wrong := (end227_sender <-> aux_end);
"""
    require("end227_" not in original and len(labels) == 9, "fresh")
    head, sep, tail = original.partition("CTLSPEC FALSE;")
    require(
        sep and tail.splitlines()[1:] == ["CTLSPEC " + tag + ";" for tag in labels[1:]],
        "original",
    )
    out = {}
    for i in [5, 6, 7, 8]:
        prop = (
            labels[i]
            .replace("aux_yes", "pr_object_restored")
            .replace("aux_no", "end227_empty")
        )
        require(prop != labels[i], "change")
        out[i] = (head + code + sep + "\nCTLSPEC " + prop + ";\n", prop)
    return original + code, out


def certify(root, key, src, old, audit):
    m, labels = selected(src / key, old)
    raw = (src / key / "queries.smv").read_text()
    text, probes = stimuli(m, raw, labels)
    d = root / key
    if not audit:
        d.mkdir()
    cmd = prompt(KEYS)
    xml = d / "queries.smv"
    script = d / "proof.cmd"
    logfile = d / "proof.log"
    info = d / "proof.json"
    args = ["NuSMV", "-int"]
    if not audit:
        xml.write_text(text)
        script.write_bytes(cmd)
        record(
            info,
            {"args": args, **named.run_process(args, d, logfile, script, 120)},
            False,
        )
    stamp = read(info)
    require(
        xml.read_text() == text
        and script.read_bytes() == cmd
        and stamp["args"] == args
        and sha(logfile.read_bytes()) == stamp["log"],
        "proof files",
    )
    result = {
        "source": sha(raw.encode()),
        "proof": sha(text.encode()),
        "ms": stamp["elapsed_ms"],
        "log": stamp["log"],
    }
    try:
        require(stamp["exit"] == 0 and not stamp["timeout"], "interrupted proof")
        positive, negative = evaluate(logfile.read_text(), KEYS)
        result.update(proved=positive == "proved", control=negative)
        require(
            positive == "proved" and negative == "inconclusive",
            "no justified substitution",
        )
    except ValueError as ex:
        result["unknown"] = str(ex)
    return result, probes


def single(d, text, label, audit, end):
    path = d / "probe.smv"
    if not audit:
        d.mkdir()
        path.write_text(text)
        limit = min(LIMIT, int(end - time.time() - 15))
        require(limit > 0, "deadline")
    else:
        limit = read(d / "trial.json")["limit"]
    require(path.read_bytes() == text.encode() and 0 < limit <= LIMIT, "input")
    args = ["NuSMV", "-dynamic", "-df", "-dcx", "-coi", "probe.smv"]
    call = trial(d, args, "trial", limit, audit, end)
    log = (d / "trial.log").read_text(errors="replace")
    out = parse_results(call, log, ["FALSE", label])
    if out["status"] == "ok":
        require(len(re.findall(r"(?m)^-- specification ", log)) == 2, "extra")
    out.update(
        probe=sha(text.encode()),
        limit=limit,
        formula=label,
        exit=call["exit"],
        timeout=call["timeout"],
    )
    record(d / "result.json", out, audit)
    return out


def main(small, large, d, end, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = plan() | larger()
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    if not audit:
        d.mkdir()
    rows = {}
    work = {}
    for folder, tag in [(small, "v212"), (large, "v213")]:
        old = read(folder / "rows.json")
        require(
            old == read(V / tag / "rows.json")
            and read(folder / "metadata.json")["solver"] == solver,
            "panel",
        )
        for k, r in sorted(old.items()):
            if pilot and k not in ["03-same", "31-different"]:
                continue
            proof, candidates = certify(d, k, folder, r, audit)
            rows[k] = {"guard": proof, "answers": {}}
            if "unknown" in proof:
                print("unproved", k, proof, flush=True)
            elif not pilot:
                for i, (text, label) in candidates.items():
                    work[k, str(i)] = (text, label)
    require(len(rows) == (2 if pilot else 28), "widths")
    record(d / "support.json", {k: r["guard"] for k, r in rows.items()}, audit)
    with ThreadPoolExecutor(16) as pool:
        tasks = {
            pool.submit(single, d / k / i, *spec, audit, end): (k, i)
            for (k, i), spec in work.items()
        }
        for f in as_completed(tasks):
            k, i = tasks[f]
            result = f.result()
            rows[k]["answers"][i] = result
            if not audit:
                print(
                    k, i, result["status"], result["answers"], result["ms"], flush=True
                )
    record(d / "results.json", rows, audit)
    valid = sum(
        v["answers"] == [ref[k]["expected"][int(i) - 1]]
        for k, r in rows.items()
        for i, v in r["answers"].items()
    )
    print(
        "unproved",
        sum("unknown" in r["guard"] for r in rows.values()),
        "tested",
        len(work),
        "matched",
        valid,
        flush=True,
    )


if __name__ == "__main__":
    main(
        *map(Path, sys.argv[1:4]),
        int(sys.argv[4]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
