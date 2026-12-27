"""Pinned v531 pairs, preserving their source names and the reusable workflow."""

import re
import sys
from pathlib import Path

from offline533 import (
    HERE,
    OUT,
    PACK,
    V,
    evidence,
    materialize,
    need,
    read,
    run,
    save,
    sha,
)

BASE = V / "v531/workflows"
KEYS = [
    "absent",
    "base",
    "call",
    "collision",
    "empty",
    "failure",
    "guard",
    "matrix",
    "overwrite",
    "parallel",
    "read",
]


def inputs():
    names = set()
    rows = {}
    for k in KEYS:
        files = [f"{k}-{n}.yml" for n in ("source", "reader")]
        if k == "call":
            files.append("library.yml")
        names.update(files)
        y = {n: (BASE / n).read_bytes() for n in files}
        uses = [
            s.split("uses:", 1)[1].strip()
            for b in y.values()
            for s in b.decode().splitlines()
            if "uses:" in s
        ]
        need(
            uses
            and all(
                re.fullmatch("actions/(upload|download)-artifact@[0-9a-f]{40}", v)
                or (k == "call" and v == "./.github/workflows/library.yml")
                for v in uses
            ),
            k,
        )
        rows[k] = {
            "hashes": {n: sha(b) for n, b in y.items()},
            "scanner": sha(b"".join(y.values()))[:16],
        }
    need(
        {p.name for p in BASE.glob("*.yml")} == names
        and len(names) == 23
        and len({r["scanner"] for r in rows.values()}) == 11,
        "fixed inputs",
    )
    return rows


def prepare(d, create=False):
    rows = inputs()
    need(rows == read((HERE / "fixed-inputs.json").read_bytes()), "changed v531 inputs")
    return materialize(d, rows, lambda _, n: (BASE / n).read_bytes(), create)


def scan(d, k, row, z):
    # v356 expects literal source.yml/reader.yml. Preserve v531's names, including the call dependency.
    sid = row["scanner"]
    cq = d / "codeql" / sid
    zz = d / "zizmor"
    names = set(row["hashes"])
    expected = {
        f"/tmp/{sid}/.github/workflows/{n}": h for n, h in row["hashes"].items()
    }
    need(
        sorted((cq / "hashes.txt").read_text().splitlines())
        == sorted(f"{h}  {p}" for p, h in expected.items()),
        (k, "hash binding"),
    )
    status = z["runs"][sid]["status"]
    need(type(status) is int and status == 0, (k, "zizmor status"))
    zlog = (zz / f"{sid}.log").read_text().splitlines()
    dblog = (cq / "db.log").read_text()
    for path in expected:
        need(
            sum("completed " in line and line.endswith(path[4:]) for line in zlog) == 1
            and "Done extracting " + path in dblog,
            (k, path),
        )
    rules = {}
    digests = {}
    alerts = {}
    for suite in ("default", "broad", "zizmor"):
        static = suite == "zizmor"
        where = (zz / f"{sid}.sarif") if static else (cq / f"{suite}.sarif")
        raw = where.read_bytes()
        digests[suite] = sha(raw)
        [sarif] = read(raw)["runs"]
        info = sarif["tool"]["driver"]
        calls = sarif["invocations"]
        need(
            calls and all(c["executionSuccessful"] is True for c in calls),
            (k, suite, "completion"),
        )
        if static:
            need(
                info["name"] == "zizmor" and info["semanticVersion"] == "1.33.1", suite
            )
        else:
            log = (cq / f"{suite}.log").read_text()
            need(
                (cq / f"{suite}.ok").is_file()
                and f"CodeQL scanned {len(names)} out of {len(names)} GitHub Actions files"
                in log,
                (k, suite, "coverage"),
            )
            need(
                info["name"] == "CodeQL"
                and info["semanticVersion"] == "2.27.6"
                and set(
                    re.findall(
                        r"/tmp/home/\.codeql/packages/codeql/actions-queries/([^/]+)/",
                        log,
                    )
                )
                == {PACK.split("/")[2]},
                suite,
            )
            notes = [x for c in calls for x in c["toolExecutionNotifications"]]
            need(
                not any(x.get("level") in ("error", "warning") for x in notes),
                (k, suite, "diagnostics"),
            )
            files = [
                p["physicalLocation"]["artifactLocation"]["uri"]
                for x in notes
                if x["descriptor"]["id"]
                == "actions/diagnostics/successfully-extracted-files"
                for p in x["locations"]
            ]
            need(
                sorted(files) == sorted(f".github/workflows/{n}" for n in names),
                (k, suite, "files"),
            )
            rules[suite] = sorted(r["id"] for r in info["rules"])
        findings = []
        for item in sarif["results"]:
            rid = item["ruleId"]
            need(
                item["locations"]
                and (rid.startswith("zizmor/") if static else rid in rules[suite]),
                rid,
            )
            positions = []
            for loc in item["locations"]:
                p = loc["physicalLocation"]
                uri = Path(p["artifactLocation"]["uri"])
                need(
                    uri.name in names
                    and uri.parts[-3:-1] == (".github", "workflows")
                    and (not static or uri.parts[-4] == sid),
                    uri,
                )
                start = p["region"]["startLine"]
                end = p["region"].get("endLine", start)
                need(
                    1
                    <= start
                    <= end
                    <= len((BASE / uri.name).read_text().splitlines()),
                    uri,
                )
                positions.append([uri.name, start, end])
            findings.append([rid, sorted(positions)])
        alerts[suite] = sorted(findings)
    return alerts, rules, digests


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        save(HERE / "fixed-inputs.json", inputs())
    else:
        op, label = sys.argv[1:]
        need(
            op in ("run", "check", "record") and re.fullmatch("[A-Za-z0-9_-]+", label),
            "mode or label",
        )
        d = OUT / ("v533-fixed-" + label)
        if op == "run":
            run(d, prepare)
        doc = evidence(d, prepare, scan)
        if op == "record":
            save(HERE / "fixed-records.json", doc)
        if op == "check":
            need(doc == read((HERE / "fixed-records.json").read_bytes()), "records")
        print(
            {
                n: {t: len(a) for t, a in v["alerts"].items()}
                for n, v in doc["records"].items()
            }
        )
