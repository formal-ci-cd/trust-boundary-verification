"""Recount the two synthetic series, the archived SARIF panel and structural cohorts."""

import json
import sys
from collections import Counter
from pathlib import Path

from controls import design, guards, manifest
from pairs import check, read, sha, syntax

HERE = Path(__file__).resolve().parent
V = HERE.parent
EX = V.parent
# An applicability assessment, not ground truth from a security report.
REASON = {
    "rsshub": "third_party_receiver",
    "spire": "pull_request_review",
    "attest": "metadata_removed_no_common_named_member",
    "rust-gcc": "no_producer_in_pair",
    "cilium": "no_cache_pair",
    "tanstack": "historical_target_event_and_cache_assumptions",
}


def sarif(p, tag, size=None):
    [run] = read(p)["runs"]
    driver = run["tool"]["driver"]
    check(
        driver["name"].lower() == tag
        and run["invocations"]
        and all(x["executionSuccessful"] is True for x in run["invocations"]),
        "scanner completion",
    )
    if size:
        check(
            driver["semanticVersion"] == "2.27.6" and len(driver["rules"]) == size,
            "suite",
        )
    else:
        check(driver["version"] == "1.33.1", "zizmor")
    signals = []
    for r in run["results"]:
        spans = []
        for loc in r["locations"]:
            x = loc["physicalLocation"]
            region = x["region"]
            spans.append(
                [
                    Path(x["artifactLocation"]["uri"]).name,
                    region["startLine"],
                    region.get("endLine", region["startLine"]),
                ]
            )
        signals.append([r["ruleId"], sorted(spans)])
    return sorted(signals)


def evaluate(d, series):
    expected = manifest(series)
    check(expected == read(d / "design.json"), "scenarios")
    results = read(d / "answers.json")
    z = read(d / "zizmor.json")
    check(
        results.keys() == expected.keys()
        and set(z["runs"]) == {r["scanner"] for r in expected.values()},
        "keys",
    )
    rows = {}
    scans = {}
    for n, r in expected.items():
        k = r["scanner"]
        folder = d / "codeql" / k
        hashes = {
            Path(f).name: h
            for h, f in (
                line.split("  ", 1)
                for line in (folder / "hashes.txt").read_text().splitlines()
            )
        }
        files = {
            p.name: sha(p) for p in (d / "inputs/0" / k / ".github/workflows").iterdir()
        }
        check(
            files
            == hashes
            == {p: h for p, h in r["files"].items() if p.endswith(".yml")},
            "YAML bytes",
        )
        check(z["runs"][k]["status"] == 0, "zizmor status")
        calls = {"zizmor": sarif(d / "zizmor" / (k + ".sarif"), "zizmor")}
        for suite, count in [("default", 17), ("broad", 27)]:
            check(
                (folder / (suite + ".ok")).is_file()
                and "CodeQL scanned 2 out of 2 GitHub Actions files"
                in (folder / (suite + ".log")).read_text(),
                "scan scope",
            )
            calls[suite] = sarif(folder / (suite + ".sarif"), "codeql", count)
        scans[k] = calls
        ans = results[n]
        check(
            ans["model"] == sha(d / "models" / n / "pair.smv")
            and ans["expected"] == r["expected"],
            "model",
        )
        rows[n] = {**ans, "scanner": k}
    table = {}
    for engine in ["ctl", "staged"]:
        for pos, stage in enumerate(["fork", "P1", "P2", "P2_write"]):
            values = Counter()
            for row in rows.values():
                bit = row[engine][pos]
                check(bit in "01?", "invalid")
                label = (
                    "unknown"
                    if bit == "?"
                    else ("T" if row["expected"][pos] == bit else "F")
                    + ("P" if bit == "1" else "N")
                )
                values[label] += 1
            table[engine + "_" + stage] = values
    return {
        "rows": rows,
        "scans": scans,
        "table": table,
        "design": sha(d / "design.json"),
        "zizmor_binary": z["binary"],
        "disagreements": sum(r["ctl"] != r["staged"] for r in rows.values()),
    }


def public(d):
    original = read(V / "v29/results.json")["models"]
    pins = read(V / "v29/source-pins.json")
    panel = read(d / "panel/results.json")["rows"]
    check(
        len(panel) == 22 and panel.keys() == original.keys() == pins.keys(), "versions"
    )
    registry = read(EX / "public-cases/registry/cases.json")["cases"]
    check(
        {c["id"] for c in registry if c["status"] != "report"} == REASON.keys(),
        "case IDs",
    )
    pairs = {}
    for key, reason in REASON.items():
        versions = (
            ["pre-incident", "mitigation"]
            if key == "tanstack"
            else [key + "-" + v for v in ["before", "after"]]
        )
        data = []
        for version in versions:
            r = panel[version]
            check(
                r["files"] == pins[version]
                and r["historical_signals"] == original[version]["archived_reports"],
                "drift",
            )
            base = d / "panel" / version
            check(sha(base / "model.smv") == r["model"], "model")
            folder = (
                d.parent
                / "registry-eval-f8bd432/tan/inputs"
                / version
                / ".github/workflows"
                if key == "tanstack"
                else base
            )
            inputs = syntax({p.name: p for p in folder.glob("*.y*ml")})
            check(
                all(inputs.values())
                and len(inputs) == (1 if key in ["rust-gcc", "cilium"] else 2),
                "input count",
            )
            actions = {a for q in inputs.values() for a in q["actions"]}
            events = {a for q in inputs.values() for a in q["events"]}
            m = read(base / "model.smv.map.json")
            data.append(
                dict(
                    version=version,
                    flattened=r["flattened"],
                    members=len(m["members"]),
                    events=sorted(events),
                    official_upload="actions/upload-artifact" in actions,
                    official_download="actions/download-artifact" in actions,
                    **{n: v["total"] for n, v in r["historical_signals"].items()},
                )
            )
        pairs[key] = {"versions": data, "p2_label": None, "reason": reason}
    check(
        [r["members"] for r in pairs["attest"]["versions"]] == [3, 0],
        "member inventory",
    )
    return {
        "report_only": [c["id"] for c in registry if c["status"] == "report"],
        "pairs": pairs,
        "flat": sum(r["flattened"] for r in panel.values()),
        "changed_since_v29": [
            k for k in sorted(panel) if panel[k]["model"] != original[k]["model"]
        ],
    }


def census(d):
    check(
        sha(d / "bundles/bundles.json")
        == "d9436cf67578d874cc406518f7e3b99733bb308d5cf5979406a4f77f200a6f41",
        "siblings",
    )
    result = read(d / "paired/pairs.json")
    unique = set()
    for group, totals in result.items():
        work = d / "paired" / group
        table = read(work / "index.json")
        check(len(table) == totals["pairs"], "pair count")
        direct = [
            r for r in table if r["pull_request"] and (r["artifact"] or r["cache"])
        ]
        totals["direct_bundles"] = len({r["bundle"] for r in direct})
        check(len(direct) == totals["pr_with_official_pair"], "official")
        check(sum(r["status"] == "flat" for r in table) == totals["flat"], "flat")
        for key, label in [(None, ""), ("external", "external_")]:
            selected = [r if key is None else r[key] for r in direct]
            complete = [r for r in selected if r["status"] == "flat"]
            check(
                len(complete) == totals[label + "direct_flat"]
                and sum(r["members"] > 0 for r in complete)
                == totals[label + "direct_with_members"],
                "member census",
            )
        check(
            sum(r["bare"] == "flat" for r in table) == totals["bare_flat"],
            "bare census",
        )
        for i, r in enumerate(table):
            unique.add((r["source"], r["reader"]))
            for prefix, trial in [("", r), ("external-", r["external"])]:
                if trial["status"] == "flat":
                    p = work / (prefix + str(i))
                    check(
                        sha(p / "model.smv") == trial["model"]
                        and b"NuSMV > OK153" in (p / "load.log").read_bytes(),
                        "load",
                    )
                    check(
                        len(read(p / "model.smv.map.json")["members"])
                        == trial["members"],
                        "map",
                    )
    return {"groups": result, "unique": len(unique)}


def score(d):
    roots = read(d / "repeat/summary.json")
    models = read(d / "panel/results.json")
    check(all(roots[n] == models[n] for n in ["binary", "solver"]), "versions")
    return {
        "roots": roots,
        "assembly": census(d),
        "public": public(d),
        "controls": evaluate(d / "controls", design),
        "guards": evaluate(d / "guards", guards),
    }


if __name__ == "__main__":
    obj = score(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        with Path(sys.argv[2]).open("x") as f:
            json.dump(obj, f, indent=2, sort_keys=True)
            f.write("\n")
    else:
        check(obj == read(HERE / "results.json"), "published results")
    for series in ["controls", "guards"]:
        s = obj[series]
        print(
            series,
            s["table"]["ctl_P2"],
            s["table"]["staged_P2"],
            "distinct scan patterns",
            len({json.dumps(x, sort_keys=True) for x in s["scans"].values()}),
        )
    print("distinct pairs", obj["assembly"]["unique"])
