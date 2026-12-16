"""Re-read queries, bytes and logs. Preserve both original and corrected experiments."""

import json
import re
import sys
from pathlib import Path

import operands
import paths
import regions
import single
from single import decode, digest, load, require


def audit(root):
    reports = {}
    binaries = set()
    for name, pin in [
        ("single", single.PIN),
        ("regions", regions.PIN),
        ("regions-original", regions.PIN),
        ("paths", paths.PIN),
        ("operands", operands.PIN),
        ("aligned", operands.ALIGNED),
    ]:
        suite = name.split("-")[0]
        index = root / suite / ("expect.json" if name == "single" else "index.json")
        require(digest(index) == pin, "expectations")
        cases = load(index)
        checks = []
        for method in ["bdd", "sat"]:
            d = root / (name + "-" + method)
            data = load(d / "results.json")
            require(data["method"] == method and cases.keys() == data["rows"].keys(), "cohort")
            binaries.add(data["binary"])
            values = {}
            admitted = 0
            checked = 0
            for k, row in data["rows"].items():
                f = d / k
                require(digest(f / "main.yml") == cases[k]["sha"], "input")
                if name == "aligned":
                    require(
                        (root / "operands" / (k + ".yml"))
                        .read_text()
                        .replace("path: dist\n", "path: dist/\n")
                        == (f / "main.yml").read_text(),
                        "extra edit",
                    )
                    require(
                        cases[k]["expect"] == load(root / "operands/index.json")[k]["expect"],
                        "expectation change",
                    )
                record = row["answers"]
                test = f / "test.smv"
                if test.exists():
                    require(
                        digest(test) == row.get("test", row["model"])
                        and digest(f / "answer.log") == row["log"],
                        "hash",
                    )
                    text = test.read_text().split("\nDEFINE\n")[-1]
                    keys = re.findall(r"^  test_(\w+) := ", text, re.MULTILINE)
                    require(keys and len(keys) == len(set(keys)), k)
                    cmds = (f / "commands").read_text().splitlines()
                    call = (
                        "check_invar"
                        if method == "bdd"
                        else "check_invar_bmc_inc -a zigzag -k "
                        + ("32" if name == "single" else "24")
                    )
                    require(
                        cmds[1] == ("go" if method == "bdd" else "go_bmc")
                        and cmds[3:-2]
                        == [
                            call + ' -p "' + q + '"'
                            for q in ["FALSE", *["!test_" + x for x in keys]]
                        ],
                        "request",
                    )
                    result = decode((f / "answer.log").read_bytes(), keys)
                    checked += len(keys)
                    if suite == "paths":
                        require(result.pop("premise"), "premise")
                    if suite in ["operands", "aligned"]:
                        require(not result.pop("early") and not result.pop("detached"), "negative")
                    require(all(record[q] == v for q, v in result.items()), "replay")
                else:
                    require(
                        record in ({"supported": False}, {"candidate": False})
                        and digest(f / "model.smv") == row["model"],
                        "missing run",
                    )
                require(test.exists() == ("log" in row), "missing log")
                values[k] = (row["model"], row.get("test"), record, row["ok"])
                admitted += row["ok"]
            checks.append(values)
        require(checks[0] == checks[1], "solver disagreement")
        expected = {"regions-original": 96, "operands": 49}.get(name, len(cases))
        require(admitted == expected, name)
        if name == "regions-original":
            require(
                all(k.startswith("combined-") for k, v in checks[0].items() if not v[-1]),
                "post control",
            )
        if name == "operands":
            require(
                all(k.startswith("cache-") for k, v in checks[0].items() if not v[-1]),
                "version control",
            )
        reports[name] = {"n": len(cases), "match": admitted, "queries": checked, "pin": pin}
        print(name, len(cases), admitted, checked)
    require(len(binaries) == 1, "mixed compiler")
    (root / "audit.json").write_text(json.dumps(reports, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
