"""Rebuild the deduplicated 81,750-model panel, run the ordinary CLI, and audit every index."""

import gzip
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
sys.path.insert(0, str(V / "v425"))
from direct425 import (
    FIELDS,
    SOLVER,
    ids,
    need,
    read,
    run,
    run_process,
    sha,
    template,
    variants,
)

TOOLS = [(V / "v456/compiler.sha256").read_text().strip(), SOLVER]


def one(item):
    root, b, i, key, flag = item
    with TemporaryDirectory(dir=root) as tmp:
        d = Path(tmp)
        y = variants(key)[int(flag)]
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
                "--exact-receipt-outcomes",
                "--compare-initial-outcomes",
                "--output",
                "pair.smv",
            ],
            d,
            "build",
        )
        need(
            c["code"] == 0 and all((d / n).read_bytes() == v for n, v in y.items()),
            (i, "input"),
        )
        smv = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        m = read(meta)
        [obj] = [o for o in m["objects"] if o["name"] == "report" and not o["cache"]]
        name = obj["id"]
        need(
            m["ir"]["jobs"][obj["job"]]["id"] == "publish"
            and len(m["object_receipts"]) == 2
            and all(r["object"] == name for r in m["object_receipts"])
            and m.get("require_successful_ancestors", False) is flag,
            (i, "scope"),
        )
        prefix = "no_delivery_" + name + "_"
        old = b"".join(
            line
            for line in smv.splitlines(keepends=True)
            if not line.startswith(
                (b"  delivery_object_", b"CTLSPEC NAME no_delivery_object_")
            )
        )
        cmd = [
            str(b),
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--answers-only",
            "--timeout",
            "180",
            "--log",
            "solver.log",
        ]
        log = d / "call.log"
        obs = run_process(cmd, d, log, limit=210)
        need(
            not obs["timeout"]
            and obs["exit"] == 0
            and obs["log"] == sha(log.read_bytes()),
            (i, "unconfirmed", obs, log.read_text()[-90:]),
        )
        r = read(log.read_bytes())
        need(
            r["initial_states_nonempty"]
            is r["ctl_initial_states_nonempty"]
            is r["answers_only"]
            is True
            and not r["witnesses"]
            and r["status"] == "completed-with-unknown-coverage"
            and "selected_properties" not in r,
            (i, "adoption"),
        )
        props = m["properties"]
        values = {p["expression"]: not p["value"] for p in r["properties"]}
        need(
            len(values) == len(r["properties"]) == len(props)
            and sum(k.startswith("no_delivery_") for k in props) == 32,
            (i, "queries"),
        )
        bits = "".join(
            str(int(values[props[prefix + phase + field]]))
            for phase in ("saved", "sent")
            for field in FIELDS
        )
        exact = ""
        for p in ("saved", "sent"):
            entry = r["deliveries"][name][p]
            part = ["0"] * 8
            src = entry["from_entry"]
            if entry["reachable"]:
                need(
                    src["exact_endings"]
                    and entry["both_from_same_initial"]
                    == values[props[prefix + p + "_same_initial"]],
                    i,
                )
                for choice in src["exact_endings"]:
                    mask = sum(
                        1 << ("gain", "plain", "missing").index(t) for t in choice
                    )
                    need(part[mask] == "0" and len(choice) == len(set(choice)), i)
                    part[mask] = "1"
            else:
                need(src is None and "both_from_same_initial" not in entry, i)
            exact += "".join(part)
        return [
            i,
            sha(old),
            bits,
            exact,
            sha(smv),
            sha(meta),
            obs["log"],
            sha((d / "solver.log").read_bytes()),
            len(props),
            obs["elapsed_ms"],
            obs["rss_bytes"],
        ]


def verify(folder, g, elapsed, jobs):
    h, control, answers, counts = sha256(), sha256(), sha256(), Counter()
    old = read((V / f"v425/{g}.json").read_bytes())
    with gzip.open(folder / "ledger.jsonl.gz") as f:
        for line, (i, _, _) in zip(f, jobs, strict=True):
            r = read(line)
            need(
                len(r) == 11
                and r[0] == i
                and template.encode(r) == line
                and len(r[2]) == 20
                and len(r[3]) == 16
                and set(r[2] + r[3]) <= {"0", "1"}
                and all(len(bytes.fromhex(r[j])) == 32 for j in (1, 4, 5, 6, 7))
                and r[-1] > 0
                and r[-2] > 0,
                (i, "record"),
            )
            h.update(line)
            control.update(template.encode(r[:3]))
            answers.update(template.encode([r[0], r[1], r[3]]))
            counts.update(rows=1, queries=r[8])
    need(
        len(jobs) == old["comparison"]["rows"]
        and control.hexdigest() == old["comparison"]["sha"],
        "prior 20",
    )
    return {
        "tools": TOOLS,
        "stage": g,
        "elapsed": elapsed,
        "counts": dict(counts),
        "ledger": h.hexdigest(),
        "old": control.hexdigest(),
        "exact": answers.hexdigest(),
    }


def main(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    need(tools() == TOOLS, "tools")
    raw = (V / "v461/registered.json").read_bytes()
    need(
        sha256(raw).hexdigest()
        == "b41bd759d9197cf16ef35e2623a7a05f4d966af0ce34cbdd01f0663b2c4316ee",
        "registration",
    )
    expected = {n: v["sha"] for n, v in read(raw).items()}
    if g == "rest":
        pilot = read((work / "pilot/report.json").read_bytes())
        need(pilot["tools"] == TOOLS and pilot["exact"] == expected["pilot"], "pilot")
    folder = work / g
    jobs = ids(g)
    final = folder / "report.json"
    if not audit:
        folder.mkdir()
        start = time.monotonic()
        with (
            (folder / "ledger.jsonl.gz").open("xb") as dst,
            gzip.GzipFile(fileobj=dst, mode="wb", compresslevel=1, mtime=0) as f,
            ProcessPoolExecutor(12) as pool,
        ):
            for j in range(0, len(jobs), 512):
                batch = jobs[j : j + 512]
                for r in pool.map(one, [(folder, b, *args) for args in batch]):
                    f.write(template.encode(r))
                if j % 8192 == 0 or len(batch) < 512:
                    print(
                        j + len(batch), round(time.monotonic() - start, 2), flush=True
                    )
        elapsed = round(time.monotonic() - start, 3)
    else:
        elapsed = read(final.read_bytes())["elapsed"]
    report = verify(folder, g, elapsed, jobs)
    if not audit:
        with final.open("xb") as out:
            out.write(template.encode(report))
    need(report == read(final.read_bytes()) and tools() == TOOLS, "audit")
    print(g, report, flush=True)
    need(report["exact"] == expected[g], "forecast")


if __name__ == "__main__":
    work, b, g, *opts = sys.argv[1:]
    need(g in ("pilot", "rest") and opts in ([], ["--audit"]), "args")
    main(Path(work), Path(b).resolve(), g, bool(opts))
