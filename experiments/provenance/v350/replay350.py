"""Paired regression checks on the closed synthetic review inputs."""

import json
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v348"))
from review348 import (
    BIN,
    SOLVER,
    check,
    digest,
    encode,
    extract,
    guard_sources,
    queries,
    setup,
)

PIN = "5819c6d5ec1c8addfbfeb41bd1d6dfcc56da5fca808c7524593949aaf3639aca"
NEW = "68ccea87278129d8d4b9ef151722e6f83174cbc4f25c2c02dac6c14a30bda98b"
TAGS = ("parallel", "sequential", "plain", "tail")


def read(p):
    def unique(pairs):
        d = dict(pairs)
        check(len(d) == len(pairs), "duplicate")
        return d

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def dump(p, x):
    with p.open("x") as f:
        json.dump(x, f, sort_keys=True, indent=2)
        f.write("\n")


def frozen():
    cases = json.loads(encode(setup()))
    check(digest(encode(cases)) == PIN and len(cases) == 72, "registration")
    return cases


def trial(d, c, b, s, audit):
    import subprocess

    def call(argv, stem):
        p = d / (stem + ".log")
        if not audit:
            with p.open("xb") as file:
                r = subprocess.run(
                    argv,
                    cwd=d,
                    stdin=subprocess.DEVNULL,
                    stdout=file,
                    stderr=subprocess.STDOUT,
                    check=False,
                    timeout=100,
                )
            dump(
                d / (stem + ".json"),
                {
                    "args": [str(x) for x in argv],
                    "exit": r.returncode,
                    "log": digest(p.read_bytes()),
                },
            )
        item = read(d / (stem + ".json"))
        check(
            item["args"] == list(map(str, argv))
            and item["log"] == digest(p.read_bytes()),
            "command",
        )
        return item["exit"], p.read_bytes()

    if not audit:
        d.mkdir()

    def bind(name, raw):
        if not audit:
            with (d / name).open("xb") as f:
                f.write(raw)
        check((d / name).read_bytes() == raw, "source")

    for n in ("reader.yml", "source.yml", "settings.json"):
        bind(n, c[n].encode())
    ret, out = call(
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "build",
    )
    row = {"input": digest(encode(c)), "code": ret}
    if ret:
        reason = out.decode().strip()
        check(
            0 < ret < 100
            and "panicked" not in reason
            and "/home/" not in reason
            and not (d / "pair.smv").exists(),
            d.name,
        )
        return {**row, "reason": reason[:480]}
    data = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = json.loads(meta)
    q = queries(m, c["questions"])
    core, sep, tail = data.partition(b"CTLSPEC NAME ")
    check(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "body"
    )
    if d.name.startswith("alias-"):
        row["s4_guard_sources"] = guard_sources(core)
    probe = (
        core
        + (
            "DEFINE\n"
            + "".join(f"  v348_{k} := ({v});\n" for k, v in q.items())
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC AG !v348_{k};\n" for k in q)
        ).encode()
    )
    bind("probe.smv", probe)
    status, log = call([s, "-ctt", "-dcx", "probe.smv"], "solver")
    check(status == 0, d.name)
    row.update(
        model=digest(data),
        map=digest(meta),
        probe=digest(probe),
        log=digest(log),
        diagnostics=[t["code"] for t in m["ir"]["diagnostics"]],
        answers=extract(log.decode(), q),
    )
    return row


def compare(old, new):
    ref = frozen()
    check(
        old["bin"] == BIN
        and old["solver"] == new["solver"] == SOLVER
        and new["bin"] == NEW,
        "binary",
    )
    a, b = old["rows"], new["rows"]
    check(a.keys() == b.keys() == ref.keys(), "keys")
    for k, r in ref.items():
        check(a[k]["input"] == b[k]["input"] == digest(encode(r)), k)
    for kind in TAGS:
        for mask in ("01", "10"):
            for rule in ("absent", "false", "true"):
                tag = f"{kind}-{rule}-{mask}"
                before = a[tag]["answers"]
                after = b[tag]["answers"]
                allowed = int(rule == "true")
                check(
                    before["failed"] == after["failed"] == 1
                    and before["done"] == after["done"] == 0,
                    tag,
                )
                check(before["to_failure"] == 1 and before["to_success"] == 0, tag)
                check(
                    after["to_success"] == allowed
                    and after["to_failure"] == 1 - allowed
                    and after["writer"] == int(mask[1 - allowed]),
                    tag,
                )
                check(
                    before["writer"] == int(mask[1])
                    and after["restored"] == before["restored"] == 1,
                    tag,
                )
    for shape in ("parallel", "sequential"):
        for label in ("success", "failure"):
            tag = f"alias-{shape}-index2-{label}"
            marker = tag.replace("index2", "marker")
            check(
                b[tag]["answers"] == b[marker]["answers"] == a[marker]["answers"]
                and a[tag]["answers"] != b[tag]["answers"],
                tag,
            )
            check(
                a[tag]["s4_guard_sources"] == ["outcome_j0_s2"]
                and b[tag]["s4_guard_sources"] == ["outcome_j0_s3"],
                tag,
            )
        for topic in ("guard", "selector", "cache"):
            tag = f"out-{shape}-index2-{topic}"
            marker = tag.replace("index2", "marker")
            check(
                b[tag]["answers"] == b[marker]["answers"] == a[marker]["answers"]
                and a[tag].get("answers") != b[tag]["answers"],
                tag,
            )
    changed = [k for k in a if a[k].get("answers") != b[k].get("answers")]
    diff = [k for k in a if a[k] != b[k]]
    print(
        "records",
        len(a),
        "changed",
        len(diff),
        "answer changed",
        len(changed),
        flush=True,
    )
    print("additional differences", sorted(set(diff) - set(changed)), flush=True)
    print("answer changes", changed, flush=True)


def run(d, b, audit, target=NEW):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    cases = frozen()
    s = Path(shutil.which("NuSMV")).resolve()

    def verify():
        check(
            digest(s.read_bytes()) == SOLVER and digest(b.read_bytes()) == target,
            "pinned tools",
        )

    verify()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(trial, d / k, c, b, s, audit) for k, c in cases.items()}
        rows = {k: t.result() for k, t in jobs.items()}
    verify()
    data = {"bin": target, "solver": SOLVER, "rows": rows}
    if not audit:
        dump(d / "results.json", data)
    check(read(d / "results.json") == data, "archive")
    return data


if __name__ == "__main__":
    prior = read(V / "v348/results.json")
    data = (
        read(V / "v350/results.json")
        if len(sys.argv) == 1
        else run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
    )
    compare(prior, data)
