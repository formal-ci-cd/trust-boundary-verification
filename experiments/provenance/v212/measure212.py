"""Timed CTL probes with independent whole-model initial and totality checks."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from panel212 import V, encode, material, plan, require, sha

sys.path.insert(0, str(V / "v194"))
from factor import parse_results, read, record, trial

PIN = "426d35c77f46870585b216d08b6c65c1c779b3374ecdcc009207bfdd86e0281b"
MODES = ("support", "all", "coi")


def probes(m, n, smv):
    jobs = m["ir"]["jobs"]
    ids = [j["id"] for j in jobs]
    require(
        len(ids) == n + 1
        and set(ids) == {"author" + str(i) for i in range(n)} | {"receive"},
        "ordering",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    target, a, b, reader = [
        ids.index(name) for name in ("author0", "author1", "author2", "receive")
    ]
    require(all(j["run"] == int(j["id"] == "receive") for j in jobs), "run")
    require(
        all(
            any(o["job"] == i and o["step"] == 1 for o in m["objects"]) for i in (a, b)
        ),
        "reports",
    )
    [o] = [v for v in m["objects"] if v["name"] == "bundle"]
    [r] = m["object_receipts"]
    require(
        o["job"] == target
        and r["object"] == o["id"]
        and r["job"] == reader
        and len(m["objects"]) == n,
        "root",
    )
    stored = m["run_pair"]["artifact_queries"]["saves"][o["id"]]
    core, sep, tail = smv.partition("CTLSPEC NAME ")
    require(sep and all(t.startswith(sep) for t in (sep + tail).splitlines()), "body")
    end = " & ".join(
        f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in range(n + 1)
    )
    core += f"""TRANS cancel_job = 0
DEFINE
  aux_ready := ({stored} & pc_j{target} = done & pc_j{a} = s1 & pc_j{b} = s1 & pc_j{reader} = waiting);
  aux_later := ({stored} & pc_j{target} = done & ((pc_j{a} = done & pc_j{b} = s1) | (pc_j{a} = s1 & pc_j{b} = done)) & pc_j{reader} = waiting);
  aux_end := ({end});
  aux_yes := (aux_end & pr_object_restored);
  aux_no := (aux_end & !pr_object_restored);
"""
    labels = [
        "FALSE",
        "AG !" + stored,
        "AG !pr_object_restored",
        "AG !pr_object_restored_contents_write",
        "AG !aux_ready",
        "AG !(aux_ready & EF aux_yes)",
        "AG !(aux_ready & EF aux_no)",
        "AG !((aux_ready & EF aux_yes) & EF aux_no)",
        "AG !((aux_later & EF aux_yes) & EF aux_no)",
    ]
    return {
        tag: (
            core
            + "".join(
                "CTLSPEC " + q + ";\n"
                for q in (labels[:1] if tag == "support" else labels)
            ),
            labels[:1] if tag == "support" else labels,
        )
        for tag in ("support", "queries")
    }


def build(d, b, r, audit, end):
    if not audit:
        d.mkdir()
    for k, blob in material(*r["args"]).items():
        if not audit:
            (d / k).write_bytes(blob)
        require((d / k).read_bytes() == blob and sha(blob) == r["sha"][k], "input")
    cmd = [
        str(b),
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
    ]
    rec = trial(d, cmd, "compile", 120, audit, end)
    require(not rec["timeout"] and rec["exit"] == 0, "compilation")
    m = read(d / "pair.smv.map.json")
    blob = (d / "pair.smv").read_bytes()
    data = probes(m, r["args"][0], blob.decode())
    pins = {}
    for k, (text, _) in data.items():
        p = d / (k + ".smv")
        if not audit:
            p.write_text(text)
        require(p.read_bytes() == text.encode(), "same query")
        pins[k] = sha(text.encode())
    return data, {
        "variables": len(m["variables"]),
        "bytes": len(blob),
        "sha": sha(blob),
        "probes": pins,
        "compile_ms": rec["elapsed_ms"],
    }


def solve(d, mode, data, audit, end):
    family = "support" if mode == "support" else "queries"
    flags = {"support": ["-ctt"], "all": [], "coi": ["-coi"]}[mode]
    cmd = ["NuSMV", "-dynamic", "-df", "-dcx", *flags, family + ".smv"]
    rec = trial(d, cmd, mode, 900, audit, end)
    body = (d / (mode + ".log")).read_text(errors="replace")
    item = parse_results(rec, body, data[family][1])
    if (
        mode == "support"
        and item["status"] == "ok"
        and "No deadlock state exists" not in body
    ):
        item.update(status="totality unknown", answers=None)
    item.update(exit=rec["exit"], timeout=rec["timeout"])
    return item


def main(d, b, end, audit, pilot, *, registry=plan, pin=PIN):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = registry()
    require(sha(encode(ref)) == pin, "plan")
    if pilot:
        ref = {k: v for k, v in ref.items() if v["args"][0] == 3}
    if not audit:
        require(time.time() + 1950 < end, "outer window")
        d.mkdir()
    record(
        d / "metadata.json",
        {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "pin": pin,
            "limit": 900,
            "workers": 21,
        },
        audit,
    )
    data = {}
    rows = {}
    for k, r in ref.items():
        data[k], rows[k] = build(d / k, b, r, audit, end)
    work = [(k, tag) for k in sorted(ref, reverse=True) for tag in MODES]
    with ThreadPoolExecutor(21) as pool:
        tasks = {
            pool.submit(solve, d / k, m, data[k], audit, end): (k, m) for k, m in work
        }
        for task in as_completed(tasks):
            k, m = tasks[task]
            obs = task.result()
            rows[k][m] = obs
            if not audit:
                print(k, m, obs["status"], obs["ms"], obs["rss"], flush=True)
    record(d / "rows.json", rows, audit)
    failures = []
    for k, r in sorted(rows.items()):
        for m in ("all", "coi"):
            if r["support"]["status"] != "ok" or r[m]["answers"] != ref[k]["expected"]:
                failures.append((k, m))
    print(len(rows), len(failures), failures, flush=True)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
