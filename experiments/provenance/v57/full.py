"""Recheck every distinct emitted SMV by the full CTL path including check_fsm."""

import argparse
import hashlib
import json
import shutil
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v49"))
from run import read, write, require, sha


def stable(x):
    return hashlib.sha256(
        json.dumps(x, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def inputs(a):
    seen = {}
    labels = defaultdict(list)
    for g in a.groups:
        folder = a.root / g
        records = read(folder / "rows.json")
        meta = read(folder / "summary.json")
        require(meta["binary"] == sha(a.binary), "binary")
        for k, r in records.items():
            if a.pilot and "1111110100" not in k and "1111110110" not in k:
                continue
            d = folder / k
            m = d / "model.smv"
            mapping = d / "model.smv.map.json"
            require(sha(m) == r["model"] and sha(mapping) == r["mapping"], "model")
            fields = sorted(read(mapping)["properties"].values())
            ans = [r[t]["answers"]["l2"] for t in ("sat", "backward")]
            require(
                ans[0] == ans[1]
                and ans[0] in ("reach", "unreachable")
                and all(
                    not r[t]["exit"] and not r[t]["timeout"]
                    for t in ("sat", "backward")
                ),
                "primary",
            )
            h = r["model"]
            if h in seen:
                require(seen[h][1:] == (fields, ans[0]), "same digest")
            else:
                seen[h] = (m, fields, ans[0])
            labels[h].append(g + "/" + k)
    require(seen, "empty")
    return seen, labels


def verify(a, h):
    m, fields, expected = a.index[h]
    d = a.out / h
    cmd = [
        a.binary,
        "verify",
        m.resolve(),
        "--dynamic-reordering",
        "--timeout",
        "180",
        "--log",
        "solver.log",
    ]
    if not a.audit:
        d.mkdir()
        with (d / "answer.json").open("xb") as data, (d / "stderr").open("xb") as err:
            r = subprocess.run(
                cmd, cwd=d, stdout=data, stderr=err, check=False, timeout=220
            )
        write(d / "exit.json", r.returncode)
    code = read(d / "exit.json")
    log = (d / "solver.log").read_text(errors="replace")
    require(log.startswith("command: NuSMV -dynamic -ctt "), "mode")
    result = read(d / "answer.json")
    status = result["status"]
    out = dict(
        status=status,
        sec=result["seconds"],
        log=sha(d / "solver.log"),
        data=sha(d / "answer.json"),
        primary="unknown",
        expected=expected,
        exit=code,
        planned=len(fields),
        total="No deadlock state exists" in log,
        initial=result["initial_states_nonempty"],
    )
    if not status.startswith("completed-"):
        return out
    require(
        code == 0
        and result["exit_code"] == 0
        and out["total"]
        and out["initial"] is True,
        "completion",
    )
    pairs = sorted((r["expression"], r["value"]) for r in result["properties"])
    require(
        [expr for expr, _ in pairs] == fields
        and all(type(v) is bool for _, v in pairs),
        "count",
    )
    [v] = [v for k, v in pairs if k == "AG !l2_target"]
    out.update(
        primary="unreachable" if v else "reach", count=len(pairs), answers=stable(pairs)
    )
    return out


def main(a):
    if not a.audit:
        a.out.mkdir()
    a.index, labels = inputs(a)
    ledger = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for h, x in zip(
            a.index, pool.map(lambda k: verify(a, k), a.index), strict=True
        ):
            ledger[h] = x
            if len(ledger) % 128 == 0:
                print(len(ledger), flush=True)
    times = [r["sec"] for r in ledger.values() if r["primary"] != "unknown"]
    counts = {}
    for g in a.groups:
        subset = [
            v
            for k, v in ledger.items()
            if any(n.startswith(g + "/") for n in labels[k])
        ]
        counts[g] = dict(
            distinct=len(subset),
            counts=Counter(r["primary"] for r in subset),
            planned=sum(r["planned"] for r in subset),
            answered=sum(r.get("count", 0) for r in subset),
        )
    overall = dict(
        binary=sha(a.binary),
        solver=sha(Path(shutil.which("NuSMV"))),
        inputs=sum(map(len, labels.values())),
        distinct=len(ledger),
        distribution=Counter(v["status"] for v in ledger.values()),
        groups=counts,
        total_confirmed=sum(r["total"] for r in ledger.values()),
        initial_confirmed=sum(r["initial"] is True for r in ledger.values()),
        inconsistent=[
            k
            for k, v in ledger.items()
            if v["primary"] not in ("unknown", v["expected"])
        ],
        answer_digest=stable({k: v.get("answers") for k, v in ledger.items()}),
        membership=stable(labels),
        median_seconds=statistics.median(times) if times else None,
        max_seconds=max(times, default=None),
    )
    for label, x in (("membership", labels), ("ledger", ledger), ("summary", overall)):
        p = a.out / (label + ".json")
        if not a.audit:
            write(p, x)
        require(read(p) == x, label)
    print(overall, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--groups", nargs="+", default=["grid56", "grid49"])
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args()
    a.binary = a.binary.resolve()
    main(a)
