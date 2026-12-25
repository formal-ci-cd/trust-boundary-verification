"""Check all receipt-generation formulas in one full verification invocation per workflow pair."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design413 import D, cases, encode, sha, snapshot

sys.path.insert(0, str(D.parent / "v412"))
from verify412 import dump, need, read, run, tools_pin


def panel(group):
    need(group in ("pilot", "rest"), "group")
    return {
        k: (y, w) for k, y, w in cases() if k.endswith("-0-rw") == (group == "pilot")
    }


def check(group, out):
    rows = out["rows"]
    ref = panel(group)
    need(
        rows.keys() == ref.keys()
        and out["tools"] == tools_pin()
        and out["pin"] == sha(encode(snapshot())),
        "scope",
    )
    for k, r in rows.items():
        want = ref[k][1]
        need(
            len(want) == 40 and encode(r["answers"]) == encode(want),
            (
                k,
                {
                    n: (want[n], r["answers"].get(n))
                    for n in want
                    if r["answers"].get(n) is not want[n]
                },
            ),
        )
        need(
            all(len(bytes.fromhex(r[n])) == 32 for n in ("model", "map", "log")),
            "records",
        )
    print(group, len(rows), flush=True)


def trial(d, b, sample, audit):
    y, want = sample
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)

    def call(label, cmd):
        p = d / (label + ".json")
        if not audit:
            dump(p, run(cmd, d, label))
        rec = read(p.read_bytes())
        need(rec["cmd"] == cmd and rec["code"] == 0, (d.name, label, rec))

    call(
        "build",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
    )
    model = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    need(
        [(o["job"], o["step"], o["name"], o["id"]) for o in m["objects"]]
        == [(0, 1, "report", "object_0"), (0, 2, "report", "object_1")],
        "generations",
    )
    need(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        m["ir"]["diagnostics"],
    )
    need(
        {(r["object"], r["job"]) for r in m["object_receipts"]}
        == {(f"object_{i}", j) for i in (0, 1) for j in (1, 2)},
        "candidates",
    )
    call(
        "check",
        [
            str(b),
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--timeout",
            "180",
            "--log",
            "raw.log",
        ],
    )
    log = (d / "raw.log").read_bytes()
    r = read((d / "check.log").read_bytes())
    need(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and b"No deadlock state exists" in log,
        "admission",
    )
    need(all((d / n).read_bytes() == v for n, v in y.items()), "inputs")
    a = {row["expression"]: row["value"] for row in r["properties"]}
    need(
        len(a) == len(m["properties"]) == len(r["properties"])
        and all(type(v) is bool for v in a.values()),
        "answers",
    )
    return {
        "model": sha(model),
        "map": sha(meta),
        "log": sha(log),
        "answers": {n: not a[m["properties"][n]] for n in want},
    }


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == tools_pin(), "tools")
    if group == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / group
    if not audit:
        d.mkdir()
    ref = panel(group)

    def work(k):
        return k, trial(d / k, b, ref[k], audit)

    with ThreadPoolExecutor(4) as pool:
        out = {
            "tools": tools(),
            "pin": sha(encode(snapshot())),
            "rows": dict(pool.map(work, sorted(ref))),
        }
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "readback")
    check(group, out)


if __name__ == "__main__":
    need((D / "expected.json").read_bytes() == encode(snapshot()), "registration")
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        allrows = {}
        for group in ("pilot", "rest"):
            doc = read((D / (group + ".json")).read_bytes())
            check(group, doc)
            allrows.update({k: r["answers"] for k, r in doc["rows"].items()})
        need(len(allrows) == 48, "total")
        for k, r in allrows.items():
            if k.startswith("split-"):
                need(r == allrows[k.removeprefix("split-")], "phases")
        print(
            [
                k
                for k, r in allrows.items()
                if r["no_boundary_outcome_saved_entry_branch"]
            ]
        )
        print(
            {
                n: sum(int(v[n]) for v in allrows.values())
                for n in next(iter(allrows.values()))
                if "both_received" in n or "missing" in n
            }
        )
