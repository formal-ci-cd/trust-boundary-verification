"""Minimal synthetic log fixtures, with no scanner, Docker, network or workflow execution."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import compare443 as c


def fixture(d):
    rows = c.sources(d, True)
    rules = c.read((c.V / "v356/scanners.json").read_bytes())["rules"]
    z = {"binary": c.ZIZMOR, "runs": {}}
    (d / "codeql/version-0.txt").write_text(c.VERSION + "\n")
    for i, row in enumerate(rows.values()):
        sid = row["scanner"]
        z["runs"][sid] = {"status": 0}
        folder = d / "codeql" / sid
        folder.mkdir()
        paths = {n: f"/tmp/{sid}/.github/workflows/{n}" for n in c.NAMES}
        (folder / "hashes.txt").write_text("".join(f'{row["hashes"][n]}  {p}\n' for n, p in paths.items()))
        (folder / "db.log").write_text("".join(f"Done extracting {p}\n" for p in paths.values()))
        base = d / "zizmor" / sid
        base.with_suffix(".log").write_text("".join(f"completed {p}\n" for p in paths.values()))
        for suite in c.TOOLS:
            alert = []
            notes = []
            if suite == "zizmor":
                driver = {"name": "zizmor", "semanticVersion": "1.33.1"}
                if i != 3:
                    loc = {"artifactLocation": {"uri": paths["reader.yml"]}, "region": {"startLine": 3 + i}}
                    alert.append({"ruleId": "zizmor/fixture", "locations": [{"physicalLocation": loc}]})
                path = base.with_suffix(".sarif")
            else:
                path = folder / f"{suite}.sarif"
                path.with_suffix(".ok").touch()
                path.with_suffix(".log").write_text(
                    f"/tmp/home/.codeql/packages/{c.PACK}rule.ql\nCodeQL scanned 2 out of 2 GitHub Actions files\n")
                driver = {"name": "CodeQL", "semanticVersion": "2.27.6",
                          "rules": [{"id": r} for r in rules[suite]]}
                for name in c.NAMES:
                    loc = {"artifactLocation": {"uri": ".github/workflows/" + name}}
                    notes.append({"descriptor": {"id": "actions/diagnostics/successfully-extracted-files"},
                                  "locations": [{"physicalLocation": loc}]})
            inv = {"executionSuccessful": True, "toolExecutionNotifications": notes}
            c.save(path, {"runs": [{"tool": {"driver": driver}, "invocations": [inv], "results": alert}]})
    c.save(d / "zizmor.json", z)
    return next(iter(z["runs"]))


def reject(d):
    try:
        c.report(d)
    except (ValueError, OSError):
        return
    raise AssertionError("accepted incomplete record")


def check():
    with tempfile.TemporaryDirectory(dir=c.D) as temp:
        d = Path(temp)
        sid = fixture(d)
        r = c.report(d)
        assert r["totals"]["default"]["with_alert"] == 0
        assert r["totals"]["zizmor"]["with_alert"] == 3
        assert [v["changed"]["zizmor"] for v in r["contrasts"]] == [[0, 0, 1], [1, 1, 1]]
        assert len(r["contrasts"][1]["changed_model_queries"]) == 2
        folder = d / "codeql" / sid
        path = folder / "default.sarif"
        raw = path.read_bytes()
        for change in ("failed", "missing_file", "wrong_rules", "wrong_version"):
            doc = json.loads(raw)
            run = doc["runs"][0]
            inv = run["invocations"][0]
            if change == "failed":
                inv["executionSuccessful"] = False
            elif change == "missing_file":
                inv["toolExecutionNotifications"].pop()
            elif change == "wrong_rules":
                run["tool"]["driver"]["rules"][0]["id"] = "fixture"
            else:
                run["tool"]["driver"]["semanticVersion"] = "0"
            path.write_text(json.dumps(doc))
            reject(d)
        path.write_bytes(raw)
        for path in (folder / "default.ok", d / "zizmor" / (sid + ".log")):
            path.rename(path.with_suffix(".moved"))
            reject(d)
            path.with_suffix(".moved").rename(path)
        source = d / "inputs" / sid / ".github/workflows/source.yml"
        content = source.read_bytes()
        source.write_bytes(content + b"\n")
        reject(d)
        source.write_bytes(content)
        (d / "inputs/unregistered").mkdir()
        reject(d)
        with patch.object(c, "D", d):
            try:
                c.main("unavailable", "example", "fixture")
            except SystemExit as e:
                assert e.code == 2
            missing = json.loads((d / "local-example/result.json").read_bytes())
            assert missing["status"] == "unavailable" and "totals" not in missing
    print("fixture only: 2 contrasts, 8 rejected records, 1 unavailable")


if __name__ == "__main__":
    with patch("subprocess.Popen", side_effect=AssertionError("external invocation")):
        check()
