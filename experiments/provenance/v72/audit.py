"""Audit definition sites, not real executions. Store only aggregate results in Git."""

import argparse, re
from collections import Counter, defaultdict
from pathlib import Path
from run import target, check, read, write, digest, definitions


def layer(c, e):
    return "root" if e["src"] == 0 else c["nodes"][e["src"]]["kind"]


def address(c, e):
    n = c["nodes"][e["src"]]
    root = c["nodes"][0]
    filename = "input.yml" if e["src"] == 0 else Path(n["path"]).name
    if (n["repo"], n["commit"]) != (root["repo"], root["commit"]):
        filename = f"external/{n['repo']}/{n['commit']}/" + filename
    return filename + ":" + e["site"]


def keys(c, e):
    if layer(c, e) != "action":
        return [address(c, e)]
    h = c["nodes"][e["src"]]["sha"]
    return [
        address(c, call) + " -> " + call["ref"] + "#" + h + "." + e["site"]
        if layer(c, call) != "action"
        else None
        for call in c["edges"]
        if call.get("dst") == e["src"]
    ]


def operation(name, ops, objects):
    if name in ["upload-artifact", "upload-artifact/merge"]:
        expected = "Upload" if name == "upload-artifact" else "MergeArtifacts"
        return any(o["kind"] == expected for o in ops) and any(not x for x in objects)
    if name == "download-artifact":
        return any(o["kind"] == "Download" for o in ops)
    check(name in ["cache", "cache/save", "cache/restore"], "unknown action")
    save = name != "cache/restore"
    restore = name != "cache/save"
    return any(
        o["kind"] == "Cache"
        and (not save or o["save"])
        and (not restore or o["restore"])
        for o in ops
    ) and (not save or any(objects))


def scores(c, edges, d, ok):
    if not ok:
        return ["rejected"] * len(edges)
    if not edges:
        return []
    m = read(d / "model.smv.map.json")
    idx = defaultdict(list)
    objects = defaultdict(list)
    for o in m["objects"]:
        objects[o["job"], o["step"]].append(o["cache"])
    for i, j in enumerate(m["ir"]["jobs"]):
        for t, step in enumerate(j["steps"]):
            src = re.sub(
                r"（caller [^）]*）(?=\.steps\[)",
                "",
                step["source"].removeprefix("./").removeprefix(str(d) + "/"),
            )
            idx[src].append((step["operations"], objects[i, t]))
    out = []
    for e in edges:
        name = e["ref"].split("@")[0].lower()[8:]
        flags = []
        for key in keys(c, e):
            flags.extend([operation(name, *args) for args in idx[key]] or [False])
        out.append(
            "all" if flags and all(flags) else "partial" if any(flags) else "missing"
        )
    return out


def group(grades):
    if not grades:
        return "absent"
    if set(grades) == {"rejected"}:
        return "rejected"
    if set(grades) == {"all"}:
        return "complete"
    if set(grades) == {"missing"}:
        return "missing"
    return "partial"


def main(dataset, dest, report):
    g = read(dataset / "resolved.json")
    old = read(dataset / "cases.json")
    result = read(dest / "results.json")
    rows = result["rows"]
    check(len(rows) == 1000 and rows.keys() == old.keys() == g.keys(), "sample")
    totals = defaultdict(Counter)
    positions = defaultdict(Counter)
    before = defaultdict(Counter)
    counts = Counter()
    breakdown = Counter()
    failures = Counter()
    change = Counter()
    matrix = Counter()
    scenario = Counter()
    for k, c in g.items():
        r = rows[k]
        base = r["plain"]
        ref = old[k]["snapshot"]
        check(
            ref["status"] == base["status"] and base.get("model") == ref.get("model"),
            "prior SMV " + k,
        )
        if base["status"] == "flat":
            counts["same_smv"] += 1
        candidates = definitions(c)
        check(bool(candidates) == ("composite" in r), "eligible")
        arm = "composite" if r.get("composite", {}).get("status") == "flat" else "plain"
        edges = [e for e in c["edges"] if target(e)]
        first = next(
            (
                x
                for x in ["root", "workflow", "action"]
                if any(layer(c, e) == x for e in edges)
            ),
            "other",
        )
        counts[first] += 1
        if ref.get("error") == "matrix":
            log = (dest / k / "plain/compile.log").read_text()
            reason = next(
                (
                    b
                    for a, b in [
                        ("生成Shell", "run"),
                        ("生成するrun", "producer"),
                        ("呼出しinput", "runtime_input"),
                        ("選択式", "selector"),
                        ("matrix input JSON: trailing comma", "trailing_comma"),
                        ("matrix input JSON:", "input_json"),
                    ]
                    if a in log
                ),
                "unknown",
            )
            matrix[first + "/" + reason] += 1
        if "scenario" in r:
            scenario[r["scenario"].get("error", r["scenario"]["status"])] += 1
        if "composite" in r:
            rec = r["composite"]
            breakdown[first + "/" + rec["status"]] += 1
            if rec["status"] != "flat":
                failures[rec.get("error", rec["status"])] += 1
        grades = {}
        for mode, current in [("plain", "plain"), ("combined", arm)]:
            row = r[current]
            ok = row["status"] == "flat"
            totals[mode][row["status"]] += 1
            if ok:
                for field in ["objects", "media", "named"]:
                    totals[mode][field] += int(bool(row[field]))
            grades[mode] = (
                scores(c, edges, dest / k / current, ok)
                if current != "plain" or mode == "plain"
                else grades["plain"]
            )
            first_scores = []
            for e, v in zip(edges, grades[mode], strict=True):
                positions[mode + "/" + layer(c, e)][v] += 1
                if layer(c, e) == first:
                    first_scores.append(v)
                    positions[mode + "/first/" + first][v] += 1
            before[mode + "/" + first][group(first_scores)] += 1
            before[mode + "/all"][group(grades[mode])] += 1
        for e, x, y in zip(edges, grades["plain"], grades["combined"], strict=True):
            if x != y:
                change[layer(c, e) + "/" + x + "->" + y] += 1
        if arm == "composite":
            change[
                "inputs_with_extra_object"
                if r[arm]["objects"] > base["objects"]
                else "no_gain"
            ] += 1
            change["extra_objects"] += r[arm]["objects"] - base["objects"]
            change["new_saves"] += int(not base["objects"] and r[arm]["objects"] > 0)
    check(
        counts["root"] == 319 and counts["action"] == 64 and counts["workflow"] == 13,
        "layers",
    )
    check(
        positions["plain/root"]["all"] == 833
        and sum(positions["plain/root"].values()) == 1039,
        "root replay",
    )
    check(
        sum(matrix.values()) == 20 and sum(before["combined/all"].values()) == 1000,
        "groups",
    )
    out = dict(
        binary=result["binary"],
        solver=result["solver"],
        trials=digest(dest / "results.json"),
        sample=counts,
        summary=totals,
        composite=breakdown,
        reasons=failures,
        first_and_all=before,
        positions=positions,
        change=change,
        matrix=matrix,
        scenario=scenario,
    )
    if report.exists():
        check(out == read(report), "different report")
    else:
        write(report, out)
    print(dict(change), dict(before["combined/all"]), dict(matrix))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["dataset", "dest", "report"]:
        p.add_argument(name, type=Path)
    a = p.parse_args()
    main(a.dataset, a.dest.resolve(), a.report)
