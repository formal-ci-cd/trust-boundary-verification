"""Compare direct prerequisite states, origin-specific receipts and negative endings."""

import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from grid import RESULTS, V, encode, form, plan, require, sha

sys.path.insert(0, str(V / "v187"))
from evaluate import dump, parse, read, run, witness

PIN = "7a1871a3cd7712dc18d6e7a3580bfe1a3c16a927b77e8dd4ae7bf3265049fbcb"


def probe(m, smv, status):
    ids = [v["id"] for v in m["ir"]["jobs"]]
    require(len(ids) == 3, "jobs")
    p, w, d = [ids.index(n) for n in ["prepare", "pack", "receive"]]
    [obj] = [v for v in m["objects"] if v["name"] == "bundle"]
    [r] = m["object_receipts"]
    require(r["object"] == obj["id"] and obj["job"] == w and r["job"] == d, "match")
    guard = "TRANS cancel_job = 0\n"
    if status == "cancel":
        guard = f"TRANS cancel_job = (case pc_j{p} = waiting & !cancelled_j{p} : {p + 1}; TRUE : 0; esac)\n"
    term = {
        "success": "done",
        "failure": "failed",
        "skipped": "skipped",
        "cancelled": "cancelled",
    }[RESULTS[status]]
    end = " & ".join(
        f"(pc_j{i} in {{done,failed,cancelled,skipped}})" for i in range(3)
    )
    text = (
        smv.partition("CTLSPEC NAME ")[0]
        + guard
        + f"""DEFINE
  test226_result := (pc_j{p} = {term});
  test226_no := ({end} & !pr_object_restored);
  test226_other := ({end} & !test226_result);
"""
    )
    props = {
        "can": "AG !pr_object_restored",
        "write": "AG !pr_object_restored_contents_write",
        "save": "AG !" + m["run_pair"]["artifact_queries"]["saves"][obj["id"]],
        "ready": "AG !test226_result",
        "also_without": "AG !test226_no",
        "unexpected": "AG !test226_other",
    }
    return text + "CTLSPEC FALSE;\n" + "".join(
        "CTLSPEC " + s + ";\n" for s in props.values()
    ), props


def one(d, b, key, r, audit):
    wd = d / key
    f = form(*r["args"])
    if not audit:
        wd.mkdir()
        for k, t in f.items():
            (wd / k).write_bytes(t)
    require({k: sha((wd / k).read_bytes()) for k in f} == r["files"], "inputs")
    out = {}

    def call(cmd, stem):
        if not audit:
            v = run(cmd, wd, stem)
            dump(
                wd / (stem + ".json"),
                {**v, "digest": sha((wd / (stem + ".log")).read_bytes())},
            )
        rec = read((wd / (stem + ".json")).read_bytes())
        raw = (wd / (stem + ".log")).read_bytes()
        require(
            rec["cmd"] == list(map(str, cmd)) and rec["digest"] == sha(raw), "commands"
        )
        require(
            rec["code"] == 0,
            stem + " " + str(rec["code"]) + raw.decode(errors="replace")[-140:],
        )
        return raw.decode()

    try:
        call(
            [
                b,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--trace-run-pair",
                "0:1",
                "--trace-pr-placement",
                "generations",
                "--output",
                "pair.smv",
            ],
            "compile",
        )
        m = read((wd / "pair.smv.map.json").read_bytes())
        out["diagnostics"] = [q["code"] for q in m["ir"]["diagnostics"]]
        text, props = probe(m, (wd / "pair.smv").read_text(), r["args"][0])
        if not audit:
            (wd / "probe.smv").write_text(text)
        require(text == (wd / "probe.smv").read_text(), "query")
        body = call(["NuSMV", "-dynamic", "-ctt", "probe.smv"], "verify")
        a, blocks = parse(body, {"properties": props})
        if a["can"]:
            witness(blocks["can"], m, "p2")
        require(a["ready"] and not a.pop("unexpected"), "not fixed")
        out.update(answers=a, probe=sha(text.encode()))
    except (OSError, ValueError, KeyError, IndexError, StopIteration) as e:
        out["unknown"] = repr(e)
    return out


def report(ref, rows):
    require(sha(encode(ref)) == PIN and rows.keys() == ref.keys(), "registry")
    metrics = defaultdict(Counter)
    diff = {}
    missing = {}
    for k, r in rows.items():
        if "unknown" in r:
            missing[k] = r["unknown"]
            continue
        a = r["answers"]
        e = ref[k]["expected"]
        require(a.keys() == e.keys(), "properties")
        names = [x for x in a if a[x] != e[x]]
        if names:
            diff[k] = names
        for tag in ("all", ref[k]["args"][-1], ref[k]["args"][0]):
            c = metrics[tag]
            c["n"] += 1
            c["unknown_expr"] += "expression" in r["diagnostics"]
            c["match"] += not names
            c["can"] += a["can"]
            c["true_can"] += e["can"]
            c["extra"] += a["can"] and not e["can"]
            c["missing"] += not a["can"] and e["can"]
            c["ambiguous"] += a["can"] and a["also_without"]
    return {"metrics": dict(metrics), "diff": diff, "not_scored": missing}


def main(d, b, audit):
    ref = plan()
    require(sha(encode(ref)) == PIN, "inputs")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(5) as pool:
        rows = dict(
            zip(ref, pool.map(lambda k: one(d, b, k, ref[k], audit), ref), strict=True)
        )
    summary = report(ref, rows)
    for key, value in [
        ("rows", rows),
        ("summary", summary),
        (
            "tools",
            {
                "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
                "binary": sha(b.read_bytes()),
            },
        ),
    ]:
        path = d / (key + ".json")
        if not audit:
            dump(path, value)
        require(read(path.read_bytes()) == value, key)
    print(
        summary["metrics"].get("all"),
        "unknown",
        len(summary["not_scored"]),
        list(summary["not_scored"].items())[:1],
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
