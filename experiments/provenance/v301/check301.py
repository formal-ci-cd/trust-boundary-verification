"""Probe all four histories and the five standard policy questions in one CTL model."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from grid301 import cases, encode, sha, workflow

P = Path(__file__).resolve().parent
V = P.parent
sys.path[:0] = [str(V / "v187"), str(V / "v297")]
from evaluate import dump, need, parse, read, run
from panel297 import SYMBOLS

PIN = "3545900e3c8126c8e8559eb449329a3c335ab08c0a4a5c5a94d53ed117aa3c5b"


def query(m, smv):
    need(
        m["primary_property"] == "no_pr_artifact_boundary"
        and m["require_artifact_selection"]
        and m["disable_cancel_input"],
        "policy",
    )
    props = {t: m["properties"]["no_" + t] for t in SYMBOLS}
    jobs = m["ir"]["jobs"]
    objects = {o["id"]: o for o in m["objects"]}
    names = {}
    for r in m["object_receipts"]:
        src = objects[r["object"]]
        j = jobs[src["job"]]
        d = jobs[r["job"]]
        need(
            (j["run"], src["step"], d["run"], r["step"]) == (0, 1, 1, 0)
            and src["name"] == "shared"
            and not src["cache"],
            "binding",
        )
        k = "ab".index(j["id"]) * 2 + ["read0", "read1"].index(d["id"])
        names[k] = m["run_pair"]["object_restorations"][r["received"]]
    need(
        len(names) == len(set(names.values())) == len(m["object_receipts"]) == 4,
        "coverage",
    )
    props.update({f"path{i}": "AG !" + names[i] for i in range(4)})
    core, sep, rest = smv.partition(b"CTLSPEC NAME ")
    need(sep and all(l.startswith(sep) for l in (sep + rest).splitlines()), "queries")
    return core + b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {q};\n".encode() for q in props.values()
    ), props


def one(k, v, d, b, audit):
    modes, order, rights = k.split("-")
    files = workflow(
        tuple(map(int, modes)),
        int(order),
        [x == "1" for x in rights[:4]],
        rights[-1] == "1",
    )
    return measure(k, v, d, b, audit, files, query)


def measure(k, v, d, b, audit, files, probe_for):
    need({n: sha(t) for n, t in files.items()} == v["hashes"], k)
    cm = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    ctl = ["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"]
    archive = d / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            p = Path(tmp)
            for n, t in files.items():
                (p / n).write_bytes(t)
            build = run(cm, p, "compile")
            need(build["code"] == 0, k)
            probe, _ = probe_for(
                read((p / "pair.smv.map.json").read_bytes()),
                (p / "pair.smv").read_bytes(),
            )
            (p / "probe.smv").write_bytes(probe)
            dump(p / "calls.json", [build, run(ctl, p, "ctl")])
            with zipfile.ZipFile(
                archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1
            ) as z:
                for f in p.iterdir():
                    z.write(f, f.name)
    with zipfile.ZipFile(archive) as z:
        need(
            not z.testzip()
            and len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == t for n, t in files.items()),
            k,
        )
        a, c = read(z.read("calls.json"))
        need(a["cmd"] == cm and a["code"] == 0 and c["cmd"] == ctl, k)
        m = read(z.read("pair.smv.map.json"))
        need(
            [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"], k
        )
        probe, props = probe_for(m, z.read("pair.smv"))
        need(probe == z.read("probe.smv"), k)
        raw = z.read("ctl.log")
        try:
            need(c["code"] == 0, str(c["code"]))
            values, _ = parse(raw.decode(), {"properties": props})
            return [
                k,
                "".join(str(int(values[t])) for t in props),
                sha(probe),
                sha(raw),
            ]
        except (KeyError, ValueError) as e:
            return [k, None, sha(probe), sha(raw), str(e)]


def score(rows, ref):
    need(len(rows) == len(ref) and {r[0] for r in rows} == ref.keys(), "missing")
    wrong = []
    unknown = []
    sums = [0] * 5
    separate = 0
    mismatch = []
    for k, bits, *_ in rows:
        if bits is None:
            unknown.append(k)
            continue
        need(len(bits) == 9 and set(bits) <= {"0", "1"}, k)
        nums = list(map(int, bits))
        sums = [a + b for a, b in zip(sums, nums[:5], strict=True)]
        e = ref[k]["expected"]
        paths = [list(divmod(i, 2)) for i, b in enumerate(nums[5:]) if b]
        if paths != e["routes"] or nums[:5] != [1, 1, 1, e["high"], e["gain"]]:
            wrong.append(k)
        rights = k.split("-")[-1]
        low = any(rights[-1] == "0" or rights[i] == "0" for i, _ in paths)
        if low and nums[3]:
            separate += 1
            if not nums[4]:
                mismatch.append(k)
    print(
        len(rows),
        sums,
        "unknown",
        len(unknown),
        "wrong",
        len(wrong),
        wrong[:3],
        "separate",
        separate,
        "extra",
        len(mismatch),
        flush=True,
    )
    return {
        "positive": sums,
        "wrong": wrong,
        "unknown": unknown,
        "separate": separate,
        "extra": mismatch,
    }


def main(d, b, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = cases()
    need(sha(encode(ref)) == PIN, "pin")
    if pilot:
        ref = {k: ref[k] for k in sorted(ref)[::59]}
    if not audit:
        d.mkdir()
    stamp = [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]
    with ThreadPoolExecutor(12) as pool:
        rows = list(pool.map(lambda k: one(k, ref[k], d, b, audit), sorted(ref)))
    need(
        stamp == [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))],
        "tools",
    )
    summary = score(rows, ref)
    if pilot:
        need(not summary["wrong"] and not summary["unknown"], "pilot")
    result = {"pin": PIN, "executables": stamp, "rows": rows, "summary": summary}
    p = d / "results.json"
    if not audit:
        dump(p, result)
    need(read(p.read_bytes()) == result, "archive")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        d = read((P / "results.json").read_bytes())
        c = cases()
        need(
            d["pin"] == sha(encode(c)) == PIN and score(d["rows"], c) == d["summary"],
            "summary",
        )
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            "--pilot" in sys.argv,
            "--audit" in sys.argv,
        )
