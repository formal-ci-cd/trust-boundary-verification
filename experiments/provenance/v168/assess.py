"""Count diagnostic signatures, not proxy labels for successful restoration."""

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import inputs
from prepare import PAIRS, dump, need, prepare, read, sha
from score import inspect


def signals(p, tool, size=None):
    [run] = read(p.read_bytes())["runs"]
    info = run["tool"]["driver"]
    need(
        info["name"].lower() == tool
        and run["invocations"]
        and all(x["executionSuccessful"] is True for x in run["invocations"]),
        "scanner exit",
    )
    if size is not None:
        need(
            len(info["rules"]) == size and info["semanticVersion"] == "2.27.6", "suite"
        )
    else:
        need(info["semanticVersion"] == "1.33.1", "zizmor")
    items = []
    for msg in run["results"]:
        locations = []
        for loc in msg["locations"]:
            at = loc["physicalLocation"]
            filename = Path(at["artifactLocation"]["uri"]).name
            need(filename in ("source.yml", "reader.yml"), "location")
            start = at["region"]["startLine"]
            locations.append([filename, start, at["region"].get("endLine", start)])
        items.append([msg["ruleId"], sorted(locations)])
    return sorted(items)


def signature(items):
    return sorted(
        [[rule, sorted(x[0] for x in positions)] for rule, positions in items]
    )


def assess(src, d):
    cases = prepare(src, d, True)
    z = read((d / "zizmor.json").read_bytes())
    need(z["runs"].keys() == {v["name"] for v in cases.values()}, "runs")
    rows = {}
    for k, r in cases.items():
        item = r["name"]
        folder = d / "codeql" / item
        names = [
            line.split() for line in (folder / "hashes.txt").read_text().splitlines()
        ]
        need(len(names) == 2 and {Path(n).name: h for h, n in names} == r["hashes"], k)
        need(z["runs"][item]["status"] == 0, k)
        calls = {"zizmor": signals(d / "zizmor" / (item + ".sarif"), "zizmor")}
        for suite, size in [("default", 17), ("broad", 27)]:
            need(
                (folder / (suite + ".ok")).is_file()
                and "CodeQL scanned 2 out of 2 GitHub Actions files"
                in (folder / (suite + ".log")).read_text(),
                suite,
            )
            calls[suite] = signals(folder / (suite + ".sarif"), "codeql", size)
        a = src / ("first" if k.startswith("g") else "second")
        cohort = src if k.startswith("g") else src / "chain"
        idx = read((cohort / "index.json").read_bytes())[k]
        log = a / (k + ".zip")
        need(
            sha(log.read_bytes())
            == read((a / "archives.json").read_bytes())["hashes"][k],
            k,
        )
        with zipfile.ZipFile(log) as archive:
            obs = inspect(archive, inputs(cohort, k, idx), idx)["answers"]
        need(obs["start"] and obs["save"] and obs["p2"] == obs["write"] == r["p2"], k)
        rows[k] = {"p2": obs["p2"], "expected": r["p2"], "signals": calls}
    pairs = {}
    for x, y in PAIRS:
        left = rows[x]["signals"]
        right = rows[y]["signals"]
        pairs[x + "-" + y] = {
            name: {
                "equal_rules_and_files": signature(left[name])
                == signature(right[name]),
                "equal_spans": left[name] == right[name],
            }
            for name in left
        }
    return {"rows": rows, "pairs": pairs, "zizmor": z["binary"]}


if __name__ == "__main__":
    result = assess(Path(sys.argv[1]), Path(sys.argv[2]))
    if len(sys.argv) > 3:
        dump(Path(sys.argv[3]), result)
    else:
        need(
            result == read((Path(__file__).parent / "results.json").read_bytes()),
            "recount",
        )
    print(
        {
            k: {n: len(v) for n, v in r["signals"].items()}
            for k, r in result["rows"].items()
        }
    )
    print(result["pairs"])
