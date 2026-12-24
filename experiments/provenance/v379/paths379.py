"""Validate complete shared prefixes and generation latches against archived text traces."""

import gzip
import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
DEMO = D.parents[2] / "examples/receipt-on-failure"
sys.path[:0] = [str(DEMO), str(D.parent / "v165"), str(D.parent / "v372")]
import missing372 as config
import run as demo
from run import check, digest
from trace165 import decode

KEYS = {"foreground": "HHR-100-01-BFF", "background": "HHR-100-01-BBF"}
FILES = ["pair.smv.map.json", "script.txt", "witness.smv", "answers.log", "pair.smv"]
EXPECTED = {
    "foreground": {"failed_empty", "passed_received", "separate"},
    "background": {"failed_received", "passed_received", "boundary", "separate"},
}


def record(d):
    data = {}
    for mode in KEYS:
        files = {n: (d / mode / n).read_bytes() for n in FILES}
        model, cmd = demo.prepare(files["pair.smv"])
        check((model, cmd) == (files["witness.smv"], files["script.txt"]), "experiment")
        m = json.loads(files["pair.smv.map.json"])
        log = files["answers.log"].decode()
        start = log.index("NuSMV > TBV379_begin")
        check("/home/" not in log[start:], "source-local path")
        data[mode] = {
            "hashes": {n: digest(blob) for n, blob in files.items()},
            "log": log[start:],
            "states": sorted(
                n for n, v in m["variables"].items() if v["kind"] != "IVAR"
            ),
            "inputs": sorted(
                n for n, v in m["variables"].items() if v["kind"] == "IVAR"
            ),
            "readers": {
                m["ir"]["jobs"][o["job"]]["id"]: o["received"] + "_pr_restored"
                for o in m["object_receipts"]
                if o["object"] == "object_2"
            },
        }
    return data


def unpack(v):
    return bytes.fromhex(v[1:]).decode()


def inspect(mode, r, previous):
    check(demo.inputs(mode) == config.inputs(KEYS[mode]), "fixture")
    check(
        [r["hashes"][n] for n in ("pair.smv", "pair.smv.map.json")] == previous[1:3],
        "previous model and mapping",
    )
    check(
        len(r["states"]) == 87 and len(r["inputs"]) == 6 and len(r["readers"]) == 2,
        "width",
    )
    truths, traces = demo.parse(r["log"])
    check({n for n, v in truths.items() if v} == EXPECTED[mode], truths)
    check(len(traces) == 2, "witnesses")
    views = {}
    prep = []
    for name, block in traces.items():
        states, actions = decode(block)
        check(len(states) == 9 and len(actions) == 8, "length")
        check(
            all(set(r["states"]) <= s.keys() for s in states)
            and all(set(r["inputs"]) <= a.keys() for a in actions),
            "partial state",
        )
        [at] = [i for i, s in enumerate(states) if s["prepared"] == "TRUE"]
        check(
            at == 2
            and states[at]["pc_j0"] == "s1"
            and all(states[at][f"object_{o}"] == "FALSE" for o in range(3)),
            "start",
        )
        prep.append((states[: at + 1], actions[:at], actions[at]))
        failed = name.startswith("failed_")
        received = name != "failed_empty"
        expected = [0, 1, 2] if failed else [1, 0, 2]
        order = []
        for i, act in enumerate(actions):
            old, new = states[i : i + 2]
            if old["pc_j0"] != "s1":
                continue
            [j] = [
                j
                for j in range(3)
                if old[f"outcome_j0_s{j + 1}"] != new[f"outcome_j0_s{j + 1}"]
            ]
            check(
                act["actor"] == "1" and int(act["parallel_choice_j0_s1"]) == j, "child"
            )
            order.append(j)
        check(order == expected, "order")
        dest = states[-1]
        check(
            dest["boundary_outcome_end"] == "TRUE"
            and dest["pc_j0"] == ("failed" if failed else "done"),
            "sender",
        )
        check(
            (dest["object_2"] == "TRUE") == received
            and (dest["pr_artifact_boundary"] == "TRUE") == (failed and received),
            "boundary",
        )
        check(
            unpack(dest["outcome_j0_s3"]) == ("success" if received else "skipped"),
            "report",
        )
        restorations = {k for k, v in r["readers"].items() if dest[v] == "TRUE"}
        check(
            restorations
            == ({"onfailure" if failed else "onsuccess"} if received else set()),
            "receiver",
        )
        views[name] = {
            "order": [j + 1 for j in order],
            "outcomes": [unpack(dest[f"outcome_j0_s{j}"]) for j in (1, 2, 3)],
            "restored": sorted(restorations),
            "job": dest["pc_j0"],
            "boundary": dest["pr_artifact_boundary"] == "TRUE",
        }
    a, b = prep
    check(a[:2] == b[:2], "shared prefix")
    check(
        {k for k, x in a[2].items() if b[2][k] != x} == {"parallel_choice_j0_s1"},
        "fork selector",
    )
    return views


def confirm(data):
    a, b = [demo.inputs(mode)["source.yml"].splitlines() for mode in KEYS]
    check(b[18] == b"        background: true" and a == b[:18] + b[19:], "one line")
    old = json.loads(gzip.decompress((D.parent / "v374/results.json.gz").read_bytes()))
    result = {k: inspect(k, data[k], old["rows"][v]) for k, v in KEYS.items()}
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raw = record(Path(sys.argv[1]))
        target = Path(sys.argv[2])
        with target.open("xb") as f:
            f.write(gzip.compress(config.encode(raw), mtime=0))
    else:
        raw = json.loads(gzip.decompress((D / "traces.json.gz").read_bytes()))
    confirm(raw)
