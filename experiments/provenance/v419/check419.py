"""Check generated formulas in the public verifier, matched to the earlier direct EF observations."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v418", "v353")]
from compare418 import (
    check as previous,
)
from compare418 import (
    dump,
    encode,
    need,
    read,
    registration,
    rows,
    sha,
    source,
)
from public353 import SOLVER, run

P = "no_delivery_object_0_"
TARGET = {
    P + "saved_entry_gain": "gain",
    P + "saved_entry_plain": "plain",
    P + "saved_same_initial": "shared_initial",
    P + "sent_same_initial": "shared_initial",
    P + "saved_entry_both_received": "shared_save",
    P + "sent_entry_both_received": "shared_send",
    "no_pr_object_restored_contents_write": "write_receipt",
    "no_pr_object_restored": "restored",
    P + "saved_entry_missing": "missing",
    P + "saved_entry_three": "three",
}
PINS = [(D / "compiler.sha256").read_text().strip(), SOLVER]


def prior(stage):
    doc = read((D.parent / "v418" / (stage + ".json")).read_bytes())
    previous(doc, stage, registration())
    return doc["rows"]


def verify(doc, stage):
    old = prior(stage)
    need(doc["tools"] == PINS and doc["rows"].keys() == old.keys(), "cohort")
    for k, r in doc["rows"].items():
        need(
            r["baseline"] == old[k]["model"]
            and all(len(bytes.fromhex(r[n])) == 32 for n in ("model", "map", "log")),
            "artifact",
        )
        want = {n: old[k]["answers"][label] for n, label in TARGET.items()}
        need(encode(r["answers"]) == encode(want), (k, want, r["answers"]))
        need(r["total"] > len(TARGET) and r["hits"] >= sum(want.values()), "full")
    print(stage, len(old), flush=True)


def one(d, b, config, old, audit):
    y = source(*config)
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)

    def call(tag, cmd):
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        r = read(p.read_bytes())
        need(r["cmd"] == cmd and r["code"] == 0, (d.name, tag, r["code"]))

    call(
        "compile",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--output",
            "pair.smv",
        ],
    )
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    kept = [
        l
        for l in raw.splitlines(keepends=True)
        if not (
            l.startswith(("CTLSPEC NAME " + P).encode()) and b"_same_initial :=" in l
        )
    ]
    base = sha(b"".join(kept))
    need(
        base == old["model"]
        and len(kept) + 2 == len(raw.splitlines())
        and all((d / n).read_bytes() == v for n, v in y.items()),
        "non-interference",
    )
    need(
        [t["code"] for t in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    call(
        "all",
        [
            str(b),
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--log",
            "raw.log",
            "--timeout",
            "180",
        ],
    )
    r = read((d / "all.log").read_bytes())
    text = (d / "raw.log").read_bytes()
    need(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and "selected_properties" not in r
        and b"No deadlock state exists" in text,
        "complete",
    )
    vals = {p["expression"]: p["value"] for p in r["properties"]}
    need(
        len(vals) == len(m["properties"]) == len(r["properties"])
        and all(type(v) is bool for v in vals.values()),
        "labels",
    )
    return {
        "baseline": base,
        "model": sha(raw),
        "map": sha(meta),
        "log": sha(text),
        "answers": {n: int(not vals[m["properties"][n]]) for n in TARGET},
        "total": len(vals),
        "hits": sum(not v for v in vals.values()),
    }


def main(root, b, stage, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == PINS, "pin")
    if stage == "rest":
        verify(read((root / "pilot/results.json").read_bytes()), "pilot")
    old = prior(stage)
    d = root / stage
    if not audit:
        d.mkdir()

    def measure(item):
        k, config = item
        return k, one(d / k, b, config, old[k], audit)

    with ThreadPoolExecutor(5) as pool:
        current = dict(pool.map(measure, rows(stage).items()))
    out = {"tools": tools(), "rows": current}
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "replay")
    verify(out, stage)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        result = []
        for g in ("pilot", "rest"):
            doc = read((D / (g + ".json")).read_bytes())
            verify(doc, g)
            result.extend(doc["rows"].values())
        print(
            sum(r["total"] for r in result),
            {n: sum(r["answers"][n] for r in result) for n in TARGET},
        )
