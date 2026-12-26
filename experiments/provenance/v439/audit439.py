"""Read saved synthetic data only. Git show retrieves the fixed A1-A5 artifacts locally."""

import csv
import gzip
import json
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]
ROOT = V.parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in (311, 356, 273)]
import compare311 as a
import compare356 as b
import compare273 as c


def read(name):
    return json.loads((V / name).read_bytes())


def git(revision, filename):
    return subprocess.check_output(["git", "show", f"{revision}:{filename}"], cwd=ROOT)


def historical():
    h = read("../stage4/historical/results.json")
    rev = h["revisions"][0]
    prefix = "results/core-artifact-tool-baselines/"
    meta = json.loads(git(rev, prefix + "property-level-comparison.json"))
    assert meta["inputSHA256"] == h["tools"]["prior"]["inputs"]
    for key, ref in zip(["prior", "current"], h["revisions"], strict=True):
        hashes = h["tools"][key]["inputs"]
        assert len(hashes) == 7 and all(sha256(git(ref, ".github/workflows/" + n)).hexdigest() == v for n, v in hashes.items())
    print("A1-A5", meta["versions"]["codeqlQueryPack"])
    for tool in ("codeql-default", "codeql-broad", "zizmor"):
        pin = meta["outputs"][tool]
        compressed = git(rev, prefix + pin["output"])
        raw = gzip.decompress(compressed)
        assert [sha256(x).hexdigest() for x in (compressed, raw)] == [pin["compressedSHA256"], pin["rawSHA256"]]
        run, = json.loads(raw)["runs"]
        drv = run["tool"]["driver"]
        assert run["invocations"] and all(i["executionSuccessful"] is True for i in run["invocations"])
        version = drv.get("semanticVersion", drv.get("version"))
        assert version == meta["versions"][tool.split("-")[0]]
        if tool != "zizmor":
            files = [Path(l["physicalLocation"]["artifactLocation"]["uri"]).name
                     for i in run["invocations"] for n in i["toolExecutionNotifications"]
                     if n["descriptor"]["id"] == "actions/diagnostics/successfully-extracted-files"
                     for l in n["locations"]]
            assert sorted(files) == sorted(meta["inputSHA256"])
            assert sorted(q["id"] for q in drv["rules"]) == read("v356/scanners.json")["rules"][tool[7:]]
        alerts = sorted([r["ruleId"], sorted({Path(l["physicalLocation"]["artifactLocation"]["uri"]).name
                         for l in r["locations"]})] for r in run["results"])
        assert len(alerts) == pin["totalFindings"]
        for key in ("prior", "current"):
            assert alerts == h["tools"][key]["scans"][tool]["findings"]
        print(tool, version, "driver rules", len(drv["rules"]), Counter(k for k, _ in alerts))
    with (V / "../stage4/october/tables/artifact.csv").open() as f:
        table = list(csv.DictReader(f))
    assert len(table) == 214 and all(v["reachable"] in ("True", "False") for v in table)
    for case in ("A1", "A2", "A3", "A4", "A5"):
        rows = [v for v in table if v["case"].startswith(case + "-")]
        positive = Counter(v["predicate"] for v in rows if v["reachable"] == "True")
        print(case, len(rows), "mock", h["archived_smv"][case]["reachable"],
              {k: positive[k] for k in ("restored", "untrusted_use", "privileged_untrusted_use")})


def counts(n, records, size):
    assert len(records) == size
    for suite in ("default", "broad", "zizmor"):
        groups = [r[suite] for r in records.values()]
        assert all(type(g) is list for g in groups)
        rules = Counter(rule for g in groups for rule, _ in g)
        print(n, suite, "records / zero / alerts", size, groups.count([]), sum(rules.values()), dict(rules))


def summaries():
    stage = read("../stage4/results/comparison.json")["cases"]
    assert len(stage) == 16
    for key, case in stage.items():
        assert all(sha256((V / "../stage4/cases" / key / name).read_bytes()).hexdigest() == pin
                   for name, pin in case["inputs"])
    print("stage4", len({tuple(map(tuple, r["inputs"])) for r in stage.values()}),
          {t: Counter(v[0] for r in stage.values() for v in r[t]) for t in ("codeql", "zizmor")})
    holdout = read("../stage4/holdout/results/scans.json")
    assert all(r["reuse"] in holdout for r in holdout.values() if "reuse" in r)
    rows = {k: {n: [[v["rule"], v["locations"]] for v in r[n]["alerts"]]
                for n in ("default", "broad", "zizmor")} for k, r in holdout.items() if "reuse" not in r}
    counts("holdout", rows, 14)
    counts(168, {k: v["signals"] for k, v in read("v168/results.json")["rows"].items()}, 8)
    counts(185, {k: v["calls"] for k, v in read("v185/rows.json").items()}, 36)
    for n, size in [(203, 1532), (207, 270), (211, 48)]:
        data = read(f"v{n}/signatures.json")
        assert not data["failed"], data["failed"]
        tags = data["by_pair" if n == 211 else "signature_by_pair"]
        counts(n, {k: data["signatures"][v] for k, v in tags.items()}, size)
    ref = c.design()
    results, alerts = c.observations(ref), c.warnings(ref)
    totals = {str(i): c.contrasts(i, ref, results, alerts) for i in (3, 4)}
    assert totals == read("v273/summary.json")
    print("v273", sum((Counter(row["contrasts"]) for row in totals.values()), Counter()))
    assert {k for k, x in read("v203/signatures.json")["v186"].items() if x is None} == {"v186-04"}
    before = read("v311/scanners.json")
    t = a.summarize(before, read("v311/observed.json"))
    assert t == read("v311/summary.json")
    counts(311, before["alerts"], 42)
    print("v311", t["counts"], Counter((bool(r["signature_changed"]), bool(r["positions_changed"]))
                                      for r in t["contrasts"] if r["from"][4] != r["to"][4]))
    after = read("v356/scanners.json")
    u = b.summarize(after)
    assert u == read("v356/summary.json")
    counts(356, {k: after["classes"][v] for k, v in after["records"].items()}, 64)
    print("v356", u["groups"]["one_line"])


def local():
    # An incomplete local archive is not evidence for zero findings.
    inventory = read("v356/scanners.json")["rules"]
    for n, rows in [(311, a.panel()), (356, b.design()[0])]:
        d = V / f"v{n}/local-first"
        if not d.is_dir():
            print(n, "local logs unavailable")
            continue
        assert (d / "codeql/version-0.txt").read_text().splitlines()[0].endswith("release 2.27.6.")
        panel = (a.prepare if n == 311 else b.prepare)(d, True)
        assert panel == rows
        z = json.loads((d / "zizmor.json").read_bytes())
        assert z["binary"] == b.ZIZMOR
        cases = {r["scanner"]: k for k, r in rows.items()}
        assert cases.keys() == z["runs"].keys()
        data = read(f"v{n}/scanners.json")
        pins = read("v356/sarif-hashes.json")
        for sid, k in cases.items():
            signals, rules, files = b.scan_one(d, k, rows[k], z)
            assert rules == inventory
            if n == 356:
                assert signals == data["classes"][data["records"][k]] and files == pins[k]
            else:
                assert signals == data["alerts"][sid]
        print(n, len(cases), "verified for all three suites")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Run without -O")
    historical()
    summaries()
    if sys.argv[1:] == ["--local"]:
        local()
