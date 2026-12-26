"""Generate each input from its key, verify twenty formulas and only then join the reference."""

import gzip
import json
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v409", "v316")]
from replay409 import membership, need, read, sha, template, variants
from scale316 import order, parse, run, run_process

SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
PINS = [(V / "v422/compiler.sha256").read_text().strip(), SOLVER]
FIELDS = [
    "",
    "_entry_gain",
    "_entry_plain",
    "_entry_missing",
    "_entry_both_received",
    "_entry_gain_missing",
    "_entry_plain_missing",
    "_entry_three",
    "_entry_stuck",
    "_same_initial",
]


def plan():
    return read((D / "registered.json").read_bytes())


def ids(phase):
    ref = plan()
    mask = bytes.fromhex(ref["accepted"])
    pilot = set(ref["pilot"])
    _, _, keys, _ = membership("full")
    chosen = [
        (i, k, flag)
        for i, (k, flag, _) in enumerate(keys)
        if mask[i // 8] & (1 << (i % 8)) and (i in pilot) == (phase == "pilot")
    ]
    need(len(chosen) == ref["phases"][phase]["rows"], "coverage")
    return chosen


def work(item):
    root, b, index, k, flag = item
    with TemporaryDirectory(dir=root) as tmp:
        d = Path(tmp)
        y = variants(k)[int(flag)]
        for n, v in y.items():
            (d / n).write_bytes(v)
        c = run(
            [
                str(b),
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--classify-receipts",
                "--compare-initial-outcomes",
                "--output",
                "pair.smv",
            ],
            d,
            "build",
        )
        need(
            c["code"] == 0 and all((d / n).read_bytes() == v for n, v in y.items()),
            ("compile", index),
        )
        smv = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        m = read(meta)
        [obj] = [v for v in m["objects"] if v["name"] == "report" and not v["cache"]]
        need(
            m["ir"]["jobs"][obj["job"]]["id"] == "publish"
            and len(m["object_receipts"]) == 2
            and all(r["object"] == obj["id"] for r in m["object_receipts"])
            and m.get("require_successful_ancestors", False) is flag,
            "binding",
        )
        prefix = "delivery_" + obj["id"] + "_"
        names = [
            "no_" + prefix + at + suffix
            for at in ("saved", "sent")
            for suffix in FIELDS
        ]
        need(
            {n for n in m["properties"] if n.startswith("no_delivery_")} == set(names)
            and len(names) == 20,
            "scope",
        )
        props = {n: m["properties"][n] for n in names}
        core, mark, tail = smv.partition(b"CTLSPEC NAME ")
        need(
            mark
            and all(v.startswith(mark) for v in (mark + tail).splitlines())
            and all(
                smv.count(f"CTLSPEC NAME {n} := {q};\n".encode()) == 1
                for n, q in props.items()
            ),
            "specs",
        )
        old = b"".join(
            v
            for v in smv.splitlines(keepends=True)
            if not v.startswith(
                (b"  delivery_object_", b"CTLSPEC NAME no_delivery_object_")
            )
        )
        probe = (
            core
            + b"CTLSPEC FALSE;\n"
            + b"".join(f"CTLSPEC {q};\n".encode() for q in props.values())
        )
        (d / "probe.smv").write_bytes(probe)
        opts = order(d, m, False, False)
        log = d / "raw.log"
        call = run_process(
            ["NuSMV", "-ctt", "-dcx", "-mono", *opts, "probe.smv"], d, log, limit=180
        )
        need(not call["timeout"] and call["exit"] == 0, ("unknown", index))
        a, _ = parse(log.read_text(), {"properties": props})
        return [
            index,
            sha(old),
            "".join(str(int(a[n])) for n in names),
            sha(smv),
            sha(meta),
            sha(probe),
            call["log"],
        ]


def check(r, phase):
    ref = plan()
    need(
        r["tools"] == PINS
        and r["registration"] == sha((D / "registered.json").read_bytes())
        and r["phase"] == phase,
        "tools",
    )
    need(
        r["comparison"] == ref["phases"][phase]
        and 0 < r["seconds"]
        and len(bytes.fromhex(r["all_fields"])) == 32,
        "cohort and answers",
    )
    print(phase, r["comparison"]["rows"], r["seconds"], flush=True)


def run_panel(root, b, phase, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    need(tools() == PINS, "versions")
    if phase == "rest":
        check(read((root / "pilot/result.json").read_bytes()), "pilot")
    d = root / phase
    jobs = ids(phase)
    ledger = d / "ledger.jsonl.gz"
    result = d / "result.json"
    if not audit:
        d.mkdir()
        start = time.monotonic()
        with (
            ledger.open("xb") as f,
            gzip.GzipFile(fileobj=f, mode="wb", compresslevel=1, mtime=0) as gz,
            ProcessPoolExecutor(16) as pool,
        ):
            for j in range(0, len(jobs), 256):
                batch = jobs[j : j + 256]
                for r in pool.map(work, [(d, b, *row) for row in batch]):
                    gz.write(template.encode(r))
                if j % 8192 == 0 or len(batch) < 256:
                    print(
                        j + len(batch), round(time.monotonic() - start, 2), flush=True
                    )
        sec = round(time.monotonic() - start, 3)
    else:
        sec = read(result.read_bytes())["seconds"]
    h = sha256()
    all_fields = sha256()
    counts = Counter()
    with gzip.open(ledger, "rb") as stream:
        for (i, _, _), line in zip(jobs, stream, strict=True):
            r = read(line)
            need(
                r[0] == i
                and len(r) == 7
                and template.encode(r) == line
                and len(r[2]) == 20
                and set(r[2]) <= {"0", "1"}
                and all(len(bytes.fromhex(v)) == 32 for v in [r[1], *r[3:]]),
                "row",
            )
            h.update(template.encode(r[:3]))
            counts[r[2]] += 1
            all_fields.update(line)
    out = {
        "phase": phase,
        "tools": tools(),
        "seconds": sec,
        "registration": sha((D / "registered.json").read_bytes()),
        "comparison": {"rows": len(jobs), "sha": h.hexdigest(), "counts": dict(counts)},
        "all_fields": all_fields.hexdigest(),
    }
    if not audit:
        with result.open("x") as f:
            print(json.dumps(out, indent=2, sort_keys=True), file=f)
    need(out == read(result.read_bytes()), "readback")
    check(out, phase)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_panel(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        for phase in ("pilot", "rest"):
            check(read((D / (phase + ".json")).read_bytes()), phase)
