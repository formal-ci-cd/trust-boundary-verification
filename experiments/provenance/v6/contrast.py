"""Compare analyzer outputs for exact, frozen synthetic inputs. No scan of outside projects."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from static_cases import PIN, blocked, check, files, read, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage4/holdout"))
from compare import checked_run, locations


def inspect(d, trial, paths, suite):
    report = checked_run(d, trial, paths, suite)
    alerts = []
    for result in report["results"]:
        positions = sorted(
            tuple(x) for x in locations(result.get("locations", []), report.get("artifacts", []))
        )
        check(
            positions and all(x[0] in {p.name for p in paths} for x in positions),
            "missing or unknown file",
        )
        alerts.append((result["ruleId"], tuple(positions)))
    return tuple(sorted(alerts))


def assess(root, out, smoke=False):
    src = root / "static"
    design = root / "relay/design.json"
    check(
        sha(design) == PIN
        and sha(src / "index.json")
        == "bdc4cf2052df925ec6651bf886cbc6920d29655c4822c2ea084cd6f5deecb1e7",
        "index",
    )
    inputs = read(design)
    index = read(src / "index.json")
    zizmor = read(src / "zizmor.json")
    check(len(index) == len(zizmor["runs"]) == 576, "inputs")
    folders = {p.name: p for p in (src / "inputs").glob("*/*")}
    check(
        len(folders) == 576 and set(folders) == {item["id"] for item in index.values()},
        "directory mismatch",
    )
    data = {}
    for tag, meta in index.items():
        id_ = meta["id"]
        args = files(folders[id_])
        key, side = tag.rsplit("-", 1)
        check(
            meta["sha"] == {p.name: sha(p) for p in args}
            and all(p.read_text() == inputs[key][side][p.name] for p in args),
            "source",
        )
        check(
            zizmor["runs"][id_]["status"] == 0 and meta["blocked"] == (blocked(key) is not None),
            "outcome",
        )
        obs = {}
        for suite in ("zizmor", "default", "broad"):
            if smoke and suite != "zizmor" and not (src / "codeql" / id_ / "broad.ok").exists():
                continue
            obs[suite] = inspect(src, id_, args, suite)
        if not smoke:
            result = read(root / "first" / key / "result.json")
            expected = "vacuous" if meta["blocked"] else "match"
            check(result["status"] == expected, "predicate differs from observation")
            check(
                all(sha(root / "first" / key / side / p.name) == sha(p) for p in args),
                "compiler input differs",
            )
        data[tag] = obs
    if smoke:
        print(Counter(k for obs in data.values() for k in obs))
        return
    groups = defaultdict(dict)
    for key in inputs:
        word, cut, op, scope = key.split("-")
        groups[(word, cut, scope)][op] = key
    check(len(groups) == 96, "triplets")
    analysis = {}
    for suite in ("zizmor", "default", "broad"):
        counts = Counter()
        by_rule = Counter()
        contrasts = defaultdict(Counter)
        for obj in data.values():
            counts["scans"] += 1
            counts["with_warning"] += int(bool(obj[suite]))
            by_rule.update(rule for rule, _ in obj[suite])
        for g in groups.values():
            check(set(g) == {"forward", "replace", "constant"}, "triple")
            block = blocked(g["forward"]) is not None
            c = contrasts["blocked" if block else "complete"]
            for side in "ab":
                rows = [data[k + "-" + side][suite] for k in g.values()]
                c["triples"] += 1
                c["same_rules_counts"] += int(len({tuple(x[0] for x in r) for r in rows}) == 1)
                c["same_rules_locations"] += int(len(set(rows)) == 1)
                c["all_silent"] += int(not any(rows))
            for k in g.values():
                c["pairs"] += 1
                c["same_on_both_inputs"] += int(data[k + "-a"][suite] == data[k + "-b"][suite])
        analysis[suite] = {"counts": counts, "rules": by_rule, "contrast": contrasts}
    print(analysis)
    out.write_text(json.dumps(analysis, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    assess(Path(sys.argv[1]), Path(sys.argv[2]), len(sys.argv) > 3)
