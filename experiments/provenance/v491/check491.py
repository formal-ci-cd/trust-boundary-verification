"""A larger, post-selected pair in which private helper failures matter."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v488"))
import measure488 as original
from design487 import at, forecast, inputs, key, prepare, signature, unpack
from measure488 import TOOLS, bits, encode, read, require, run_process, sha


def cases():
    for i in (1082, 1122):
        mode = at(i)[3]
        require(key(*at(i)) == f"B-01-{mode}D-ab-wr-0", i)
        for count in (0, 1, 6, 14, 26):
            for shape in ("wide", "chain") if count > 1 else ("wide",):
                y = inputs(*at(i))
                for j in range(count):
                    start = f"  extra{j}:\n"
                    if j and shape == "chain":
                        start += f"    needs: [extra{j - 1}]\n"
                    memo = prepare(i, "one")["source.yml"].split(b"  extra0:\n")[1]
                    y["source.yml"] += start.encode() + memo.replace(
                        b"name: extra-0", f"name: extra-{j}".encode()
                    )
                if count == 1:
                    require(y == prepare(i, "one"), i)
                yield (
                    f"{count:02d}-{shape}-{mode}",
                    ("pilot" if count <= 6 else "rest"),
                    y,
                    i,
                )


def registration():
    spec = {}
    for k, g, y, i in cases():
        code = forecast(i, not k.startswith("00"))
        spec[k] = [g, signature(y), code, sha(encode(unpack(code)))]
    require(len(spec) == 16, "size")
    return {"tools": TOOLS, "inputs": spec, "plan": sha((D / "plan.md").read_bytes())}


def run(folder, b, k, y, audit):
    def perform(args, stem, timeout=None):
        location = folder / (stem + ".json")
        log = folder / (stem + ".log")
        if not audit:
            with location.open("xb") as f:
                f.write(encode([args, run_process(args, folder, log, limit=timeout)]))
        cmd, r = read(location.read_bytes())
        require(cmd == args and r["log"] == sha(log.read_bytes()), k)
        return r

    if not audit:
        folder.mkdir()
        for n, v in y.items():
            (folder / n).write_bytes(v)
    require(all((folder / n).read_bytes() == v for n, v in y.items()), k)
    build = perform(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--no-job-limit",
            "--exact-receipt-outcomes",
            "--compare-initial-outcomes",
            "--output",
            "pair.smv",
        ],
        "compile",
    )
    require(build["exit"] == 0, k)
    meta = (folder / "pair.smv.map.json").read_bytes()
    m = read(meta)
    count = int(k[:2])
    jobs = m["ir"]["jobs"]
    require(
        [j["id"] for j in jobs]
        == [
            "a",
            "b",
            *sorted(f"extra{a}" for a in range(count)),
            "receive0",
            "receive1",
        ],
        k,
    )
    require(
        [(v["job"], v["name"]) for v in m["objects"]]
        == [(0, "report-a"), (1, "report-b")]
        + [(j, "extra-" + v["id"][5:]) for j, v in enumerate(jobs[2:-2], 2)],
        k,
    )
    require(
        [(v["job"], v["object"]) for v in m["object_receipts"]]
        == [(2 + count, "object_0"), (3 + count, "object_1")]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        k,
    )
    row = perform(
        [
            str(b),
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--large-bdd-tables",
            "--answers-only",
            "--timeout",
            "43200",
            "--log",
            "solver.log",
        ],
        "verify",
        43320,
    )
    raw = (folder / "solver.log").read_bytes()
    row.update(
        solver=sha(raw),
        mapping=sha(meta),
        model=sha((folder / "pair.smv").read_bytes()),
        inputs=signature(y),
        planned=len(m["properties"]),
        compile_ms=build["elapsed_ms"],
    )
    payload = (folder / "verify.log").read_bytes()
    if row["timeout"] or row["exit"]:
        row["unknown"] = (
            "timeout" if row["timeout"] or b'"status": "timeout"' in payload else "exit"
        )
        return row
    report = read(payload)
    require(
        b"No deadlock state exists" in raw
        and raw.count(b"TBV_BDD_CHECKS_FINISHED") == 1
        and report["status"] == "completed-with-unknown-coverage"
        and report["initial_states_nonempty"]
        is report["ctl_initial_states_nonempty"]
        is report["answers_only"]
        is True
        and not report["witnesses"],
        k,
    )
    answers = {a["expression"]: a["value"] for a in report["properties"]}
    row["observed"] = bits(m, report, 2)
    row["truth"] = {n: answers[m["properties"][n]] for n in unpack(row["observed"])}
    return row


def check(g, doc):
    reg = registration()
    require(
        reg == read((D / "expected.json").read_bytes())
        and doc["tools"] == TOOLS
        and doc["rows"].keys() == {k for k, t, _, _ in cases() if t == g},
        "scope",
    )
    totals = Counter()
    for k, r in doc["rows"].items():
        _, sig, code, h = reg["inputs"][k]
        require(
            r["inputs"] == sig
            and r["rss_bytes"] > 0
            and r["elapsed_ms"] > 0
            and all(
                len(bytes.fromhex(r[n])) == 32
                for n in ["solver", "mapping", "model", "log"]
            ),
            k,
        )
        if "unknown" in r:
            require("truth" not in r and (r["timeout"] or r["exit"]), k)
            totals[r["unknown"]] += 1
            continue
        require(
            not r["exit"]
            and not r["timeout"]
            and code == r["observed"]
            and r["truth"] == unpack(code)
            and sha(encode(r["truth"])) == h,
            k,
        )
        totals.update(complete=1, queries=r["planned"], compared=67)
    print(g, totals, flush=True)
    return totals


def main(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
    original.guard()

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(
        registration() == read((D / "expected.json").read_bytes())
        and tools() == TOOLS
        and g in ("pilot", "rest"),
        "setup",
    )
    if g == "rest":
        require(
            check("pilot", read((work / "pilot/results.json").read_bytes()))["complete"]
            == 8,
            "pilot",
        )
    root = work / g
    if not audit:
        root.mkdir()
    rows = {}
    with ThreadPoolExecutor(8) as pool:
        jobs = {
            pool.submit(run, root / k, b, k, y, audit): k
            for k, t, y, _ in cases()
            if t == g
        }
        for task in as_completed(jobs):
            k = jobs[task]
            r = rows[k] = task.result()
            print(
                k,
                r.get("unknown", r.get("observed", "")[:3]),
                r["elapsed_ms"],
                r["rss_bytes"],
                flush=True,
            )
    doc = {"tools": tools(), "rows": rows}
    path = root / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(doc))
    require(read(path.read_bytes()) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json").open("xb") as f:
            f.write(encode(registration()))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        work, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "options")
        main(Path(work), Path(b).resolve(), g, bool(flags))
