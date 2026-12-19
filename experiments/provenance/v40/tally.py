"""Aggregate translation structure only. No execution or vulnerability classification."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v4"))
from cohort import RESTORE, SAVE, annotate, digest, require

MERGE = "upload-artifact/merge"
DIRECT = SAVE | RESTORE | {MERGE}
GROUPS = ["dev", "confirm"]


def read(p):
    return json.loads(p.read_bytes())


def lines(p):
    return list(map(json.loads, p.read_text().splitlines()))


def reason(path):
    first = path.read_text().splitlines()[0]
    for word, kind in [
        ("外部再利用workflowの原本が必要", "external"),
        ("No such file or directory", "local"),
        ("matrix", "matrix"),
        ("jobs mapping", "jobs"),
        ("RUNNER_TEMP", "temp"),
    ]:
        if word in first:
            return kind
    return "other"


def grade(s):
    if s["status"] == "rejected":
        return "rejected"
    if not s["n"]:
        return "unlinked"
    if s["action"].startswith("setup-"):
        return s["status"]
    if s["action"] == MERGE:
        return s["merge_grade"]
    roles = []
    if s["action"] in SAVE:
        roles.append(s["status"])
    if s["action"] in RESTORE:
        roles.append(s["lookup"])
    return roles[0] if len(set(roles)) == 1 else "partial"


def cause(s):
    if s["grade"] not in ("none", "partial"):
        return s["grade"]
    for k in [
        "workspace-path",
        "action-contract",
        "artifact-format",
        "artifact-name-expression-unresolved",
        "artifact-upload-selector-domain",
        "cache-save-selector-domain",
    ]:
        if k in s["diag"]:
            return k
    return "other"


def summarize(data):
    def volume(items):
        return {
            "steps": len(items),
            "files": len({s["key"] for s in items}),
            "grades": Counter(s["grade"] for s in items),
        }

    rows = [s for r in data for s in r["sites"]]
    core = [s for s in rows if s["action"] in DIRECT]
    setup = [s for s in rows if s["action"] not in DIRECT]
    report = {
        "inputs": len(data),
        "compiled": sum(not r["error"] for r in data),
        "actions": {},
        "roles": {},
        "flags": {},
        "rejections": {},
    }
    for e in sorted({r["error"] for r in data if r["error"]}):
        cases = [r for r in data if r["error"] == e]
        report["rejections"][e] = {
            "inputs": len(cases),
            "core_inputs": sum(
                any(s["action"] in DIRECT for s in r["sites"]) for r in cases
            ),
            "setup_only": sum(
                bool(r["sites"]) and all(s["action"] not in DIRECT for s in r["sites"])
                for r in cases
            ),
        }
    report["all"] = volume(core)
    report["no_alias"] = volume([s for s in core if not s["via"]])
    report["setup"] = volume(setup)
    for a in sorted({s["action"] for s in rows}):
        block = [s for s in rows if s["action"] == a]
        report["actions"][a] = {
            **volume(block),
            "failures": Counter(s["cause"] for s in block if s["grade"] != "all"),
        }
        if a not in DIRECT:
            continue
        fields = {}
        for key in sorted({f for s in block for f in s["fields"]}):
            matches = [s for s in block if key in s["fields"]]
            fields[key] = {
                **volume(matches),
                "expression": sum(key in s["expr"] for s in matches),
            }
        report["actions"][a]["fields"] = fields
    for label, pool, field in [
        ("save", SAVE, "status"),
        ("restore", RESTORE, "lookup"),
    ]:
        group = [s for s in core if s["action"] in pool]
        report["roles"][label] = {
            "total": Counter(s.get(field, "rejected") for s in group),
            "direct": Counter(s.get(field, "rejected") for s in group if not s["via"]),
            "alias": Counter(s.get(field, "rejected") for s in group if s["via"]),
        }
    for key in [
        "via",
        "hashfiles",
        "lookup_true",
        "archive_off",
        "multi",
        "matrix",
        "step-if",
        "job-if",
        "glob",
        "exclude",
        "expr",
    ]:
        report["flags"][key] = volume(
            [
                s
                for s in core
                if (
                    key in s["flags"]
                    or key in s["shape"].split("-")
                    or (key != "expr" and s.get(key))
                )
            ]
        )
    for key in ["name", "key", "path"]:
        report["flags"][key + "-expression"] = volume(
            [s for s in core if key in s["expr"]]
        )
    gaps = [s for s in core if s["grade"] not in ("all", "rejected")]
    paths = [s for s in core if s["cause"] == "workspace-path"]
    report["gap"] = volume(gaps)
    report["failure_reasons"] = Counter(s["cause"] for s in gaps)
    report["path_volume"] = volume(paths)
    report["setup_roles"] = Counter((s["mode"] + "/" + s["grade"]) for s in setup)
    report["setup_requested"] = volume(
        [s for s in setup if s["mode"] in ("expression", "explicit")]
    )
    report["path_refs"] = {}
    for tag in (
        "step-run",
        "step-action",
        "env-literal-workflow",
        "env-indirect",
        "env-unresolved",
        "matrix",
        "other-job",
        "root",
        "other",
    ):
        hit = [s for s in paths if tag in s["dependencies"]]
        report["path_refs"][tag] = {
            **volume(hit),
            "prior_env_marker": sum(s["prior_env"] for s in hit),
            "source_output_marker": sum(s["output_marker"] for s in hit),
        }
    report["named_site_diagnoses"] = {
        code: volume([s for s in core if s["grade"] == "all" and code in s["diag"]])
        for code in (
            "artifact-region-unexpressed",
            "hashfiles-key-unknown",
            "cache-key-evaluation",
            "cache-version",
            "artifact-path-region",
        )
    }
    report["dependencies"] = Counter(
        "+".join(s["dependencies"]) or "no-expression" for s in paths
    )
    report["matrix_partial"] = [
        {k: s[k] for k in ["action", "n", "save", "restore", "diag"]}
        for s in gaps
        if s["grade"] == "partial"
    ]
    report["sites_by_group"] = {}
    for scope in ["other", "save", "candidate"]:
        ids = {r["key"] for r in data if r["scope"] == scope}
        g = [s for s in gaps if s["key"] in ids]
        z = [s for s in paths if s["key"] in ids]
        report["sites_by_group"][scope] = {
            "gaps": volume(g),
            "paths": volume(z),
            "reasons": Counter(s["cause"] for s in g),
            "path_dependencies": Counter(
                "+".join(s["dependencies"]) or "no-expression" for s in z
            ),
        }
    report["path_groups"] = Counter("+".join(s["paths"]) or "empty" for s in paths)
    report["path_by_action"] = {
        k: Counter("+".join(s["paths"]) or "empty" for s in paths if s["action"] == k)
        for k in sorted(DIRECT)
    }
    report["contract_refs"] = Counter(
        s["action"]
        + "@"
        + (
            s["ref"].split("@")[1]
            if s["ref"].split("@")[1].startswith("v")
            else "other"
        )
        for s in gaps
        if s["cause"] == "action-contract"
    )
    report["diagnosed_all"] = Counter(
        code for s in core if s["grade"] == "all" for code in s["diag"]
    )
    report["no_same_site_diagnostic"] = sum(
        not s["diag"] and s["grade"] == "all" for s in core
    )
    report["groups"] = Counter(r["group"] for r in data)
    report["cross"] = Counter(r["group"] + "/" + r["scope"] for r in data)
    report["distinct_sha"] = len({r["sha"] for r in data})
    report["gap_only_path"] = sum(
        {
            s["cause"]
            for s in r["sites"]
            if s["action"] in DIRECT and s["grade"] != "all"
        }
        == {"workspace-path"}
        for r in data
    )
    for name, subset in [
        ("compiled_files", [r for r in data if not r["error"]]),
        ("candidate_files", [r for r in data if r["scope"] == "candidate"]),
    ]:
        report[name] = Counter(code for r in subset for code in r["diagnoses"])
    require(sum(report["groups"].values()) == len(data), "groups")
    require(len(core) == sum(report["all"]["grades"].values()), "steps")
    require(len(gaps) == sum(report["failure_reasons"].values()), "gaps")
    return report


def collect(root):
    base = root / "base"
    records = read(base / "records.json")
    require(
        len(records) == 1000 and len({r["key"] for r in records}) == 1000,
        "denominator",
    )
    extra = lines(root / "fields.jsonl")
    lexical = [x for group in GROUPS for x in lines(root / (group + ".jsonl"))]
    rows = []
    for r, x, l in zip(records, extra, lexical, strict=True):
        key = r["key"]
        d = base / key
        require(
            key == x["key"] == f"{key.split('-')[0]}-{l['id']:03d}"
            and r["source"] == x["sha"] == l["sha"] == digest(d / "input.yml"),
            "source",
        )
        err = reason(d / "compile.log") if r["exit"] else None
        m = None
        if not err:
            p = d / "model.smv.map.json"
            require(
                r["flat"]
                and digest(p) == r["mapping"]
                and digest(d / "model.smv") == r["model"],
                "translation",
            )
            m = read(p)
        sites = []
        for site, addon in zip(
            annotate(l["sites"], m, "input.yml"), x["sites"], strict=True
        ):
            require(
                all(site[k] == addon[k] for k in ("src", "line", "ref"))
                and addon["via"] == ("step-alias" in site["flags"]),
                "site",
            )
            s = {**site, **addon, "key": key}
            if m and s["action"] == MERGE:
                positions = {
                    (j, t)
                    for j, job in enumerate(m["ir"]["jobs"])
                    for t, step in enumerate(job["steps"])
                    if step["source"].removeprefix("./") == "input.yml:" + s["src"]
                    and any(o["kind"] == "MergeArtifacts" for o in step["operations"])
                }
                n = len(
                    positions
                    & {(o["job"], o["step"]) for o in m["objects"] if o.get("merge")}
                )
                s["merge_grade"] = (
                    "none" if not n else "all" if n == s["n"] else "partial"
                )
            s["grade"] = grade(s)
            s["cause"] = cause(s)
            sites.append(s)
        direct = [s for s in sites if s["action"] in DIRECT]
        tags = {s["grade"] for s in direct}
        group = (
            "absent"
            if not direct
            else "rejected"
            if err
            else "complete"
            if tags == {"all"}
            else "mixed"
            if tags & {"all", "partial"}
            else "missing"
        )
        scope = (
            "candidate" if r.get("media") else "save" if r.get("objects") else "other"
        )
        rows.append(
            {
                "key": key,
                "sha": r["source"],
                "error": err,
                "group": group,
                "scope": scope,
                "sites": sites,
                "diagnoses": sorted({z["code"] for z in m["ir"]["diagnostics"]})
                if m
                else [],
            }
        )
    return rows


def main(root, out):
    rows = collect(root)
    result = {
        k: summarize([r for r in rows if r["key"].startswith(k + "-")]) for k in GROUPS
    }
    result["total"] = summarize(rows)
    result["records_sha"] = digest(root / "base/records.json")
    out.mkdir()
    for name, body in [("summary", result), ("local", rows)]:
        with (out / (name + ".json")).open("x") as f:
            json.dump(body, f, indent=2, ensure_ascii=False, sort_keys=True)
    print(result["total"]["all"], result["total"]["groups"])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
