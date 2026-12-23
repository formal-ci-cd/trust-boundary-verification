"""Separate independent initial states, one common initial state and one checkpoint."""

import resource
import shutil
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v247"), str(V / "v253")]
from multi253 import PIN as OTHER
from multi253 import plan, probe
from recount247 import data
from routes247 import PIN, dump, encode, parse, read, registry, require, run, sha

Y = "(denied_outcome_saved & EF denied_outcome_yes)"
Z = "(denied_outcome_saved & EF denied_outcome_no)"
PROPS = {
    "saved_yes": "AG !" + Y,
    "saved_no": "AG !" + Z,
    "same_initial": f"!(EF {Y} & EF {Z})",
    "same_save": f"AG !({Y} & EF denied_outcome_no)",
    "receipt": "AG !denied_artifact_restored",
}


def cohort():
    reg = registry()
    cases = plan()
    require(sha(encode(reg)) == PIN and sha(encode(cases)) == OTHER, "fixtures")
    _, frozen = data()
    previous = read((V / "v253/results.json").read_bytes())
    out = {}
    for k, case in cases.items():
        p = case["expected"]
        o = previous["rows"][k]
        require(p == o["observed"], k)
        out[k] = (
            case["sha"],
            o["probe"],
            [p["restore"], p["no"], False, False, p["restore"]],
        )
    for k, case in reg.items():
        if k.startswith("A-"):
            q, truth = case["routes"][0]
            require(q["to_job"] == "receive", k)
            out[k] = (
                case["sha"],
                frozen[k][0],
                [truth[4], truth[5], truth[4] and truth[5], truth[6], truth[1]],
            )
    require(len(out) == 840, "coverage")
    return out


def read_model(src, k, entry, head):
    multi = k.startswith("M")
    file = src / ("v253" if multi else "v248") / ((k if multi else k + "-0") + ".zip")
    with zipfile.ZipFile(file) as z:
        require(not z.testzip() and len(z.namelist()) == len(set(z.namelist())), k)
        raw = z.read("pair.smv")
        cfg = read(z.read("settings.json"))
        for n, h in entry[0].items():
            value = z.read(n)
            if not multi and n == "settings.json":
                c = cfg.copy()
                require(
                    c.pop("denied_artifact_route")
                    == {
                        "from_job": "author0",
                        "from_step": 1,
                        "name": "bundle",
                        "to_job": "receive",
                        "to_step": 0,
                    },
                    k,
                )
                require(c == read_inputs[k], "scenario")
                continue
            require(sha(value) == h, k)
        if multi:
            blob, _, _ = probe(
                raw, read(z.read("pair.smv.map.json")), cfg["trace_run_pair"][0]
            )
        else:
            blob = b"".join(
                s
                for s in raw.splitlines(keepends=True)
                if not s.startswith((b"  denied_", b"CTLSPEC NAME no_denied_"))
            )
        if not multi and head:
            require(blob.count(head) == 1, "exact reviewed constraint")
            blob = blob.replace(head, b"")
        require(sha(blob) == entry[1], "historical observation")
    header, sep, tail = raw.partition(b"CTLSPEC NAME ")
    require(sep and all(x.startswith(sep) for x in (sep + tail).splitlines()), "core")
    text = (
        header
        + b"CTLSPEC FALSE;\n"
        + "".join("CTLSPEC " + f + ";\n" for f in PROPS.values()).encode()
    )
    return raw, text


def trial(d, src, k, entry, audit, head):
    raw, text = read_model(src, k, entry, head)
    cmd = ["NuSMV", "-ctt", "-dynamic", "-dcx", "test.smv"]
    if not audit:
        d.mkdir()
        (d / "test.smv").write_bytes(text)
        dump(d / "run.json", run(cmd, d, "raw"))
    r = read((d / "run.json").read_bytes())
    require(r["cmd"] == cmd and (d / "test.smv").read_bytes() == text, k)
    log = (d / "raw.log").read_bytes()
    result = {"model": sha(raw), "probe": sha(text), "log": sha(log)}
    try:
        require(r["code"] == 0, k)
        answers, _ = parse(log.decode(), {"properties": PROPS})
        result["answers"] = answers
    except (KeyError, ValueError) as ex:
        result["unknown"] = str(ex)
    return result


def compare(results, ref):
    require(ref.keys() == results.keys(), "keys")
    for group in ("M", "A"):
        keys = [k for k in ref if k.startswith(group)]
        unknown = [k for k in keys if "unknown" in results[k]]
        diff = [
            k
            for k in keys
            if k not in unknown
            and [results[k]["answers"][p] for p in PROPS] != ref[k][2]
        ]
        print(
            group,
            len(keys),
            "unknown",
            len(unknown),
            unknown[:2],
            "different",
            len(diff),
            diff[:2],
        )
        a = [results[k]["answers"] for k in keys if k not in unknown]
        for r in a:
            require(
                r["same_save"]
                <= r["same_initial"]
                <= (r["saved_yes"] and r["saved_no"]),
                "containment",
            )
        print(
            {t: sum(r[t] for r in a) for t in PROPS},
            "independent",
            sum(r["saved_yes"] and r["saved_no"] for r in a),
        )
        require(not unknown and not diff, "comparison")


def main(d, src, audit, pilot, head):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = cohort()
    if pilot:
        ref = {
            k: v
            for k, v in ref.items()
            if k
            in [
                "M000",
                "M001",
                "M236",
                "M647",
                "A-NC-1-success-1-early-a",
                "A-NC-1-success-1-late-a",
            ]
        }
        require(len(ref) == 6, "pilot")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(8) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(lambda k: trial(d / k, src, k, ref[k], audit, head), ref),
                strict=True,
            )
        )
    result = {"solver": sha(Path(shutil.which("NuSMV")).read_bytes()), "rows": rows}
    if not audit:
        dump(d / "results.json", result)
    require(result == read((d / "results.json").read_bytes()), "audit")
    compare(rows, ref)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        compare(
            read(Path(__file__).with_name("results.json").read_bytes())["rows"],
            cohort(),
        )
    else:
        from design247 import material

        read_inputs = {
            k: read(y["settings.json"]) for k, y, _ in material() if k.startswith("A-")
        }
        reviewed = None
        if "--reviewed-head" in sys.argv:
            sys.path.insert(0, str(V / "v272"))
            from recheck import HEAD

            reviewed = HEAD
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            "--audit" in sys.argv,
            "--pilot" in sys.argv,
            reviewed,
        )
