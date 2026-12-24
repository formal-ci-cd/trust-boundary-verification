"""Check the registered job predicates in chunks. Preserve compressed raw evidence on the host."""

import gzip
import resource
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v364"))
from check364 import digest, dump, original, probe, read, run
from register375 import (
    CONDITION,
    LABELS,
    MODES,
    D,
    features,
    inputs,
    need,
    orders,
    previous,
    registration,
    template,
)

TOOLS = [
    "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020",
    previous.TOOLS[1],
]
PIN = "b3d6126f0db3176504c3c477b3f2f10b3a74c6d8aacfbaf073609f4d2e388575"


def frozen():
    summary, reg = registration()
    need(
        summary == read((D / "expected.json").read_bytes())
        and summary["digest"] == PIN,
        "registered",
    )
    return summary, reg


def questions(k, m, raw, want, *, edges=None):
    c, t, guards = k.split("-")
    deps = orders.covers(int(c, 16)) if edges is None else edges
    common = {n: v for n, v in want.items() if not n.startswith("j") or n == "joint"}
    smv, props = probe(m, raw, common)
    jobs = m["ir"]["jobs"]
    need(len(common) == 33 and b"obs375_" not in smv, k)
    wrapper, tail = smv.split(b"CTLSPEC FALSE;\n")
    new = ""
    for i, name in enumerate(LABELS):
        [slot] = [ix for ix, v in enumerate(jobs) if v["id"] == name and v["run"] == 0]
        job = jobs[slot]
        need(
            job["condition"] == CONDITION[guards[i]]
            and sorted(job["needs"]) == sorted(LABELS[x] for x, y in deps if y == i),
            (k, name, job["condition"]),
        )
        need(job["steps"][1]["continue_on_error"] == bool(int(t, 16) & (1 << i)), name)
        for ans in ["skipped", "failed", "done"]:
            n = f"j{i}_{ans}"
            new += f"  obs375_{n} := pc_j{slot} = {ans};\n"
            props[n] = "AG !obs375_" + n
            tail += f"CTLSPEC {props[n]};\n".encode()
    need(props.keys() == want.keys() and len(props) == 48, "labels")
    need(
        {j["id"]: j["permissions"]["contents"] for j in jobs if j["run"] == 1}
        == {"onsuccess": "read", "onfailure": "write"},
        "permissions",
    )
    return wrapper + new.encode() + b"CTLSPEC FALSE;\n" + tail, props


def observation(scratch, b, k, prediction, labels, audit, *, source=inputs):
    bits, stamp = prediction
    y = source(k)
    need(
        digest(template.encode({n: digest(v) for n, v in y.items()})) == stamp, "inputs"
    )
    want = dict(zip(labels, [v == "1" for v in bits], strict=True))
    raw, mapping = original(scratch / "source", b, y, audit)
    m = read(mapping)
    flag = "require_successful_ancestors"
    need(
        m.get(flag, False) is read(y["settings.json"]).get(flag, False),
        "condition scope",
    )
    model, props = questions(k, m, raw, want)
    record = run(scratch / "full", model, props, want, m, 43200, audit)
    out = scratch / "observation.json"
    if not audit:
        dump(out, record)
    need(read(out.read_bytes()) == record, "observation")
    need(
        "unknown" not in record and record["exit"] == 0 and not record["timeout"],
        (k, "unknown"),
    )
    answers = "".join(str(record["answers"][n]) for n in labels)
    return [
        answers,
        digest(raw),
        digest(mapping),
        digest(model),
        record["log"],
        record["elapsed_ms"],
        record["rss_bytes"],
    ]


def one(root, b, k, prediction, labels, audit, *, source=inputs):
    # Only this call's ephemeral files are released. The case packet remains on disk.
    proof = root / (k + ".json.gz")
    with TemporaryDirectory(dir=root) as tmp:
        wd = Path(tmp)
        if audit:
            contents = read(gzip.decompress(proof.read_bytes()))
            for name, data in contents.items():
                rel = Path(name)
                need(
                    not rel.is_absolute()
                    and ".." not in rel.parts
                    and len(rel.parts) <= 2,
                    "relative path",
                )
                (wd / rel).parent.mkdir(exist_ok=True)
                (wd / rel).write_bytes(data.encode())
        try:
            observed = observation(wd, b, k, prediction, labels, audit, source=source)
        finally:
            if not audit:
                contents = {
                    str(p.relative_to(wd)): p.read_bytes().decode()
                    for p in wd.rglob("*")
                    if p.is_file()
                }
                with proof.open("xb") as f:
                    f.write(
                        gzip.compress(
                            template.encode(contents), compresslevel=2, mtime=0
                        )
                    )
        return observed + [digest(proof.read_bytes())]


def check(data, keys, reg, summary, complete=False, *, tools=TOOLS):
    need(
        data["tools"] == tools
        and data["pin"] == summary["digest"]
        and set(keys) == data["rows"].keys(),
        "coverage",
    )
    totals = defaultdict(Counter)
    errors = []
    for k, (bits, model, meta, probe_sha, log, elapsed, rss, packet) in data[
        "rows"
    ].items():
        need(
            all(
                len(bytes.fromhex(x)) == 32
                for x in [model, meta, probe_sha, log, packet]
            )
            and elapsed > 0
            and rss > 0,
            "evidence",
        )
        need(len(bits) == 48 and set(bits) <= set("01"), "answers")
        if bits != reg[k][0]:
            errors.extend(
                (k, n, x, v)
                for n, x, v in zip(summary["labels"], bits, reg[k][0], strict=True)
                if x != v
            )
            continue
        row = dict(zip(summary["labels"], [x == "1" for x in bits], strict=True))
        totals[k[-5:]].update({n: int(v) for n, v in features(row).items()})
    if complete or errors or len(keys) == 102:
        print(
            len(keys),
            "settings",
            len(keys) * 48,
            "queries",
            len(errors),
            "differences",
            errors[:6],
            flush=True,
        )
    need(not errors, "mismatch")
    if complete:
        need(
            set(totals) == set(MODES)
            and dict(totals) == summary["counts"]
            and set(keys) == reg.keys(),
            "final analysis",
        )
        print("conditions confirmed", flush=True)


def save(path, data, audit):
    if not audit:
        with path.open("xb") as f:
            f.write(gzip.compress(template.encode(data), mtime=0))
    need(read(gzip.decompress(path.read_bytes())) == data, "readback")


def main(root, b, mode, audit, *, registry=frozen, tools=TOOLS, source=inputs):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def identity():
        return [digest(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    need(mode in ["pilot", "main"] and identity() == tools, "version")
    summary, reg = registry()
    pilot = set(summary["pilot"])
    data = {"tools": tools, "pin": summary["digest"], "rows": {}}
    if mode == "main":
        data = read(gzip.decompress((root / "pilot/results.json.gz").read_bytes()))
        check(data, pilot, reg, summary, tools=tools)
    parent = root / mode
    if not audit:
        parent.mkdir()
    selected = [k for k in reg if (k in pilot) == (mode == "pilot")]

    def task(k):
        return one(path, b, k, reg[k], summary["labels"], audit, source=source)

    with ThreadPoolExecutor(5) as pool:
        for n in range(0, len(selected), 240):
            part = selected[n : n + 240]
            path = parent / f"batch-{n:05}"
            if not audit:
                need(shutil.disk_usage(root).free > 50 * 1024**3, "free disk")
                path.mkdir()
            block = {
                "tools": tools,
                "pin": summary["digest"],
                "rows": dict(zip(part, pool.map(task, part), strict=True)),
            }
            save(path / "block.json.gz", block, audit)
            check(block, part, reg, summary, tools=tools)
            data["rows"].update(block["rows"])
            if n % 2400 == 0:
                print(mode, len(data["rows"]), flush=True)
    need(identity() == tools, "changed version")
    check(
        data,
        reg if mode == "main" else pilot,
        reg,
        summary,
        mode == "main",
        tools=tools,
    )
    save(parent / "results.json.gz", data, audit)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        summary, reg = frozen()
        check(
            read(gzip.decompress((D / "results.json.gz").read_bytes())),
            reg,
            reg,
            summary,
            True,
        )
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
