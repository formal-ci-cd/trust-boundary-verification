"""Distinguish old data, a receipt event and current data on inert synthetic jobs."""

from pathlib import Path
from itertools import product
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse, threading, resource, sys, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v117"))
from corpus import digest, read, emit, require, sha
from stages import build, extract, verify, solve, NAMES, check_solver
from joint import fixture
from trace79 import atom

BUILD = "25c12031fd6440ff525fa0e52ffad45d88522d58abc3ea4133d18dedf02c7a37"


def marker(root, name, value):
    path = root + "/" + name
    return f"mkdir -p {path.rsplit('/', 1)[0]} && echo '{value}' > {path}"


def material():
    common = read(V / "v136/results1.json")
    require(
        digest(V / "v136/results1.json")
        == "4a571155bdac4f31d820dd5ebbd8b949f681ff9d36ecbc14cca9a68bd7e8066c",
        "reference",
    )
    bits = [False, True]
    for n, (name, old, created, fails, download, write, fork, tail) in enumerate(
        product(
            ["sample.txt", "nested/sample.txt"],
            [None, "blue", "amber"],
            bits,
            bits,
            bits,
            bits,
            bits,
            ["keep", "rewrite", "delete"],
        )
    ):
        [entry] = [
            x
            for x in common
            if x["name"] == name
            and x["previous"] == (old + "\n" if old else None)
            and x["extract"] == (created and download)
        ]
        data = fixture(
            dict(
                medium="artifact",
                origin="fork" if fork else "internal",
                save=True,
                receive=download,
                permission="write" if write else "read",
                create=True,
                enabled=True,
                after="keep",
                label="amber",
            )
        )
        src = data["source.yml"].decode()
        pos = src.index("      - if: true")
        mark = src.index("      - if: true", pos + 1)
        src = (
            src[:pos]
            + "      - run: "
            + marker("container", "sibling.txt", "green")
            + "\n      - if: "
            + str(created).lower()
            + "\n        run: "
            + marker("container", name, "amber")
            + "\n"
            + src[mark:]
        )
        if fails:
            src += "      - run: exit 1\n"
        data["source.yml"] = src.encode()
        raw = data["reader.yml"].decode()
        before = marker("inbox", name, old) if old else "echo ready"
        after = {
            "keep": "echo finished",
            "rewrite": marker("inbox", name, "amber"),
            "delete": "rm -f inbox/" + name,
        }[tail]
        require(
            raw.count("    steps:\n") == 1 and raw.count("run: echo finished") == 1,
            "reader",
        )
        raw = raw.replace(
            "    steps:\n", "    steps:\n      - run: " + before + "\n"
        ).replace("run: echo finished", "run: " + after)
        data["reader.yml"] = raw.encode()
        args = [
            "--trace-pr-placement",
            "stages",
            "--trace-lineage",
            "object_0:" + name,
            "--lineage-receipt",
            "1:1",
            "--assume-upload-input",
        ]
        got = entry["written"]
        exists = entry["after"] is not None
        expected = dict(
            initial=True,
            stored=True,
            context=fork,
            prior=old is not None,
            saved=fork and created,
            receipt=got,
            placed=fork and got,
            right=fork and got and write,
            has_file=exists,
            shared=got,
            residual=got and tail == "keep",
            lost=got and tail != "keep",
            old_only=exists and not got,
            final_file=(exists and tail == "keep") or tail == "rewrite",
            finish=True,
        )
        yield (
            f"i{n:04}",
            data,
            dict(
                files={k: sha(v) for k, v in data.items()},
                opts=args,
                expected=expected,
                design=dict(
                    name=name,
                    old=old,
                    created=created,
                    source_failed=fails,
                    download=download,
                    write=write,
                    fork=fork,
                    tail=tail,
                ),
            ),
        )


def trial(b, d, f, r, audit):
    m = build(b, d, f, audit, r["opts"])
    if not isinstance(m, dict):
        return dict(status="not_compiled", reason=m)
    rp = m["run_pair"]
    [p] = [
        x for x in rp["placements"] if rp.get("selected", x["placed"]) == x["placed"]
    ]
    name = r["design"]["name"]
    require(
        p["receipt"]["relative_path"] == name
        and p["receipt"]["destination"] == "/workspace/inbox/" + name,
        "binding",
    )
    file = p["file"]
    prev = "pc_j1 = s1"
    here = "pc_j1 = s2"
    done = "pc_j1 = done"
    hit = p["placed"]
    expected_exit = "failed" if r["design"]["source_failed"] else "done"
    q = dict(
        initial="TRUE",
        stored="object_0",
        context=NAMES[0],
        prior=f"({prev} & {file})",
        saved=NAMES[1],
        receipt=hit,
        placed=NAMES[2],
        right=NAMES[3],
        has_file=f"({here} & {file})",
        shared=f"({here} & {file}_shared)",
        residual=f"({done} & {file}_shared)",
        lost=f"({done} & {hit} & !{file}_shared)",
        old_only=f"({here} & {file} & !{hit})",
        final_file=f"({done} & {file})",
        finish=f"({done} & pc_j0 = {expected_exit})",
    )
    smv = d / "pair.smv"
    answers = {m: solve(d / m, smv, q, m, 120, audit) for m in ("sat", "backward")}
    full = verify(b, smv, d / "ctl", "ctl", 180, audit)
    ctl = (
        extract(read(d / "ctl/answer.json"))
        if full["answer"] != "unknown"
        else ["unknown"] * 4
    )
    expected = {k: "reach" if v else "unreachable" for k, v in r["expected"].items()}
    computed = answers["backward"]["answer"]
    other = answers["sat"]["answer"]
    require(computed.keys() == other.keys() == expected.keys(), "queries")
    target = [computed[n] for n in ("context", "saved", "placed", "right")]
    status = (
        "unknown"
        if "unknown" in [*computed.values(), *other.values(), *ctl]
        else (
            "match" if computed == other == expected and ctl == target else "difference"
        )
    )
    return dict(
        model=digest(smv),
        mapping=digest(d / "pair.smv.map.json"),
        status=status,
        ctl=ctl,
        methods=answers,
        difference=[n for n, v in expected.items() if not computed[n] == other[n] == v],
    )


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    b = a.binary.resolve()
    require(digest(b) == BUILD, "binary")
    data = {k: (f, r) for k, f, r in material()}
    plan = {k: r for k, (f, r) in data.items()}
    p = a.dest / "plan.json"
    if a.freeze:
        emit(p, plan)
        print(len(plan), digest(p))
        return
    require(digest(p) == a.pin and read(p) == plan, "plan")
    keys = list(data)
    if a.small:
        keys = keys[::19] + keys[-1:]
    out = a.dest / ("pilot" if a.small else "all")
    if not a.audit:
        out.mkdir()
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {pool.submit(trial, b, out / k, *data[k], a.audit): k for k in keys}
        for i, t in enumerate(as_completed(tasks), 1):
            rows[tasks[t]] = t.result()
            if i % 64 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(x["status"] for x in rows.values()),
                    flush=True,
                )
    emit(out / "rows.json", rows)
    print(
        len(rows),
        Counter(x["status"] for x in rows.values()),
        Counter(t for x in rows.values() for t in x.get("difference", [])),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("dest", type=Path)
    for f in ("small", "audit", "freeze"):
        p.add_argument("--" + f, action="store_true")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--pin")
    main(p.parse_args())
