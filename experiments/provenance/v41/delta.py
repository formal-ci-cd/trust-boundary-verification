"""Compare step mappings on pinned historical inputs. No security queries."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v40"))
from audit import check_position
from tally import DIRECT, collect, digest, read, require


def delta(before, after):
    prior = read(V / "v40/summary.json")
    require(digest(before / "base/records.json") == prior["records_sha"], "reference")
    before_summary = read(before / "table/summary.json")
    require(before_summary == prior, "baseline totals")
    old = collect(before)
    new = collect(after)
    require(new == read(after / "table/local.json"), "local report")
    x = read(before / "base/records.json")
    y = read(after / "base/records.json")

    def change(a, b):
        return str(a) + " -> " + str(b)

    grades = Counter()
    groups = Counter()
    sites = Counter()
    records = Counter()
    scopes = Counter()
    first = Counter()
    reach_names = Counter()
    joint = Counter()
    setup = Counter()
    unbound = Counter()
    diagnostics = Counter()
    for l, r, a, b in zip(old, new, x, y, strict=True):
        require(
            l["key"] == r["key"] == a["key"] == b["key"] and a["source"] == b["source"],
            "identity",
        )
        groups[change(l["group"], r["group"])] += 1
        scopes[change(l["scope"], r["scope"])] += 1
        # A model can gain one concrete member without representing every action.
        if l["scope"] == "candidate" or r["scope"] == "candidate":
            classes = []
            for site, row in [(l, a), (r, b)]:
                candidate = site["scope"] == "candidate"
                require(candidate == bool(row.get("media")), "media")
                if not candidate:
                    classes.append("outside")
                    continue
                require(row["objects"] and row["flat"], "candidate model")
                material = row["material"]
                require((material == "named") == bool(row["named"]), "named member")
                classes.append(site["group"] + "/" + material)
            joint[change(*classes)] += 1
        first[change(l["error"] or "accepted", r["error"] or "accepted")] += 1
        if a.get("named", 0) != b.get("named", 0):
            reach_names[change(a.get("named", 0), b.get("named", 0))] += 1
        category = (
            "unchanged"
            if a == b
            else "acceptance"
            if a["exit"] != b["exit"]
            else "model"
            if a.get("model") != b.get("model")
            else "mapping"
        )
        records[category] += 1
        m = (
            read(after / "base" / r["key"] / "model.smv.map.json")
            if not r["error"]
            else None
        )
        if m and a != b:
            diagnostics.update(set(r["diagnoses"]) - set(l["diagnoses"]))
        for i, j in zip(l["sites"], r["sites"], strict=True):
            require(
                all(i[k] == j[k] for k in ("src", "ref", "line", "via")), "same site"
            )
            if j["action"] not in DIRECT:
                if j["mode"] in ("explicit", "expression"):
                    setup[change(i["grade"], j["grade"])] += 1
                    if i["grade"] == "other" and j["grade"] == "unbound":
                        require(
                            not j.get("save") and "setup-cache-unresolved" in j["diag"],
                            "fabricated save",
                        )
                        # Count by the source diagnostic of the frozen version, without publishing the YAML.
                        prev = read(before / "base" / r["key"] / "model.smv.map.json")
                        tags = {
                            key
                            for d in prev["ir"]["diagnostics"]
                            for key in ("pnpm", "yarn")
                            if d["code"] == "setup-cache-manager-unsupported"
                            and d["source"].endswith(":" + j["src"])
                            and f'"{key}"' in d["message"]
                        }
                        require(len(tags) == 1, "manager")
                        unbound.update(tags)
                continue
            require(check_position(j, m) == j["grade"], "second grader")
            edge = change(i["grade"], j["grade"])
            grades[edge] += 1
            if i["grade"] != j["grade"]:
                sites[" / ".join([i["action"], i["cause"], edge])] += 1
    require(sum(grades.values()) == prior["total"]["all"]["steps"], "position count")
    orig = read(V / "v40/controls.json")["cases"]
    latest = read(after / "mini/summary.json")["cases"]
    require(set(latest) == set(orig) and len(latest) == 40, "mini")
    controls = Counter()
    for k, row in latest.items():
        require(
            row["paths"] == ["/workspace/store"] and row["role"] == "all",
            "mini location",
        )
        controls[change(orig[k]["role"], row["role"])] += 1
    return {
        "setup": setup,
        "supported_unbound": unbound,
        "added_diagnostics": diagnostics,
        "input_rows": records,
        "groups": groups,
        "scope": scopes,
        "first_error": first,
        "named": reach_names,
        "candidate_transitions": joint,
        "roles": grades,
        "changed_sites": sites,
        "mini": controls,
    }


if __name__ == "__main__":
    src, dest, out = map(Path, sys.argv[1:])
    summary = delta(src, dest)
    with out.open("x") as target:
        json.dump(summary, target, sort_keys=True, indent=2)
        target.write("\n")
    print(summary)
