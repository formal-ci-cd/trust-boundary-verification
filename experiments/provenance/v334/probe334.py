"""Check helper PC vectors in the compiled SMV using two checkpoints."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design334 import V, frozen, generate, questions, read, registry, require, sha
from scale316 import dump
from scale316 import run as compile_cmd

sys.path.insert(0, str(V / "v328"))
from test328 import run

PIN = "2a11718b13b6ee25c903c200dc0b3168d78ed6cd66b2753a78c75a89f2630d25"
STAMP = [
    "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]


def validate(k, r, rec):
    indices = rec["indices"]
    h = r["h"]
    require(set(indices) == set(range(1, h + 1)) and len(indices) == h, k)
    spec, _, exp = questions(indices, r["edges"], 0, h + 1, r["mode"])
    require(
        sha(frozen(exp)) == r["predictions"]
        and len(exp) == r["count"]
        and sum(exp.values()) == r["yes"],
        k,
    )
    require(rec["spec"] == sha(spec.encode()), "query identity")
    actual = rec["observation"]
    require(
        "unknown" not in actual
        and not actual["errors"]
        and actual["exit"] == 0
        and not actual["timeout"],
        k,
    )
    need = {n: int(v) for n, v in exp.items()}
    require(
        actual["answers"] == need
        and all(type(v) is int for v in actual["answers"].values()),
        k,
    )


def one(d, b, k, r, audit):
    h, edges, mode = r["h"], r["edges"], r["mode"]
    y = generate(h, edges, r["kind"], mode)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if not audit:
        d.mkdir()
        for n, content in y.items():
            (d / n).write_bytes(content)
        dump(d / "build.json", compile_cmd(cmd, d, "compile"))
    obs = read((d / "build.json").read_bytes())
    require(
        {n: sha((d / n).read_bytes()) for n in y} == r["hashes"]
        and obs["cmd"] == cmd
        and obs["code"] == 0,
        k,
    )
    mapping = (d / "pair.smv.map.json").read_bytes()
    m = read(mapping)
    require(
        m["require_artifact_selection"]
        and m.get("disable_cancel_input", False) == (mode != "cancel")
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "premises",
    )
    jobs = m["ir"]["jobs"]
    ids = [j["id"] for j in jobs]
    require(ids[0] == "build" and ids[-1] == "inspect" and len(ids) == h + 2, "binding")
    pc = [ids.index("report" + str(i + 1)) for i in range(h)]
    for i, j in enumerate(pc):
        require(
            set(jobs[j]["needs"])
            == {"report" + str(u + 1) for u, v in edges if v == i},
            "needs",
        )
    raw = (d / "pair.smv").read_bytes()
    body, sep, tail = raw.partition(b"CTLSPEC NAME ")
    require(sep and all(x.startswith(sep) for x in (sep + tail).splitlines()), "body")
    spec, props, want = questions(pc, edges, 0, h + 1, mode)
    probe = body + spec.encode()
    result = run(d / "questions", probe, props, want, m, 900, audit)
    return {
        "model": sha(raw),
        "map": sha(mapping),
        "spec": sha(spec.encode()),
        "indices": pc,
        "observation": result,
    }


def main():
    ref = registry()
    require(sha(frozen(ref)) == PIN, "design")
    path = Path(__file__).with_name("results.json")
    if len(sys.argv) > 1:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        d, b = (Path(x).resolve() for x in sys.argv[1:3])

        def stamp():
            return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

        audit = "--audit" in sys.argv
        if "--initial" in sys.argv:
            ref = {k: r for k, r in ref.items() if k.startswith("series2-K-")}
        require(stamp() == STAMP, "tools")
        if not audit:
            d.mkdir()
        with ThreadPoolExecutor(2) as pool:
            runs = {k: pool.submit(one, d / k, b, k, r, audit) for k, r in ref.items()}
            data = {
                "pin": PIN,
                "stamp": STAMP,
                "rows": {k: t.result() for k, t in runs.items()},
            }
        require(stamp() == STAMP, "tools")
        path = d / "results.json"
        if not audit:
            dump(path, data)
        require(read(path.read_bytes()) == data, "replay")
    out = read(path.read_bytes())
    require(
        out["pin"] == PIN
        and out["stamp"] == STAMP
        and out["rows"].keys() == ref.keys(),
        "group",
    )
    for k, r in ref.items():
        validate(k, r, out["rows"][k])
    print(
        len(ref),
        sum(r["count"] for r in ref.values()),
        sum(r["yes"] for r in ref.values()),
    )


if __name__ == "__main__":
    main()
