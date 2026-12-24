"""Anonymous syntax counts on pinned inputs and maps. Never execute or echo input text."""

import json
import re
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import yaml

GRAPH_DIGEST = "0a74a3c383e1b107f62f512977c74b0cfd176daabb1d5ff1f188a40eaef92786"
COMPILER_DIGEST = "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020"
OPS = {
    "actions/upload-artifact": "Upload",
    "actions/download-artifact": "Download",
    "actions/upload-artifact/merge": "MergeArtifacts",
}
CAUSES = {
    "action-contract": "contract",
    "artifact-format": "format",
    "path-quoted-pattern": "quoted",
    "path-shell-token": "shell notation",
    "path-reserved-env": "reserved environment",
    "artifact-name-expression-unresolved": "unresolved name",
    "artifact-upload-selector-domain": "empty candidates",
}


def check(ok):
    if not ok:
        raise ValueError("inconsistent aggregate")


def verified(path, want):
    payload = path.read_bytes()
    check(sha256(payload).hexdigest() == want)
    return payload


def read(path):
    return json.loads(path.read_bytes())


def source(graph, e):
    # Same logical position as the frozen site inventory (v72).
    root = graph["nodes"][0]
    n = graph["nodes"][e["src"]]
    name = "input.yml" if not e["src"] else Path(n["path"]).name
    if (n["repo"], n["commit"]) != (root["repo"], root["commit"]):
        name = f"external/{n['repo']}/{n['commit']}/" + name
    return name + ":" + e["site"]


def addresses(graph, e):
    idx = e["src"]
    if graph["nodes"][idx]["kind"] != "action":
        return [source(graph, e)]
    return [
        None
        if graph["nodes"][call["src"]]["kind"] == "action"
        else source(graph, call)
        + " -> "
        + call["ref"]
        + "#"
        + graph["nodes"][idx]["sha"]
        + "."
        + e["site"]
        for call in graph["edges"]
        if call.get("dst") == idx
    ]


def indexed(d, result):
    model = json.loads(verified(d / "model.smv.map.json", result["mapping"]))

    def normalize(s):
        return re.sub(
            r"（caller [^）]*）(?=\.steps\[)",
            "",
            s.removeprefix("./").removeprefix(str(d) + "/"),
        )

    entries = defaultdict(list)
    objects = {(o["job"], o["step"]) for o in model["objects"] if not o["cache"]}
    for j, job in enumerate(model["ir"]["jobs"]):
        for i, step in enumerate(job["steps"]):
            entries[normalize(step["source"])].append(
                ({op["kind"] for op in step["operations"]}, (j, i) in objects)
            )
    diagnostics = defaultdict(set)
    for item in model["ir"]["diagnostics"]:
        diagnostics[normalize(item["source"])].add(item["code"])
    return entries, diagnostics


def sites(graph, results, root):
    for key, g in graph.items():
        check(re.fullmatch(r"(dev|confirm)-[0-9]{3}", key))
        ops = [
            e
            for e in g["edges"]
            if e["kind"] == "action"
            and e["ref"].lower().partition("@")[0] in OPS
            and e["ref"].partition("@")[2]
        ]
        if not ops:
            continue
        trial = results[key]
        arm = (
            "composite"
            if trial.get("composite", {}).get("status") == "flat"
            else "plain"
        )
        flat = trial[arm]["status"] == "flat"
        if flat:
            index, diagnostics = indexed(root / key / arm, trial[arm])
        for e in ops:
            kind = OPS[e["ref"].lower().partition("@")[0]]
            if not flat:
                check(trial[arm]["status"] == "rejected")
                yield key, e, kind, "rejected"
                continue
            names = addresses(g, e)
            flags = []
            for name in names:
                flags.extend(
                    [
                        kind in kinds and (kind == "Download" or exists)
                        for kinds, exists in index[name]
                    ]
                    or [False]
                )
            check(flags and len(set(flags)) == 1)
            if flags[0]:
                reason = "mapped"
            elif not any(index[n] for n in names):
                check(g["nodes"][e["src"]]["kind"] == "action")
                reason = "composite"
            else:
                check(e["src"] == 0)
                codes = set().union(*(diagnostics[n] for n in names))
                [reason] = [CAUSES[v] for v in codes if v in CAUSES]
            yield key, e, kind, reason


def step_at(get, node, e):
    idx = e["src"]
    doc = get(node[idx]["sha"])
    if idx and node[idx]["kind"] == "action":
        steps = doc["runs"]["steps"]
        match = re.fullmatch(r"runs\.steps\[(\d+)\]", e["site"])
        check(match)
        i = int(match[1])
    else:
        match = re.fullmatch(r"jobs\.(.+)\.steps\[(\d+)\]", e["site"])
        check(match)
        steps = doc["jobs"][match[1]]["steps"]
        i = int(match[2])
    check(steps[i]["uses"] == e["ref"])
    return steps[i], steps[:i]


def feature(text):
    return bool(re.search(r"(?i)\bsteps\s*(?:\.|\[)", text))


def definition(doc):
    tags = set()
    if doc.get("outputs"):
        tags.add("published")
        for v in doc["outputs"].values():
            value = str(v.get("value", ""))
            if re.fullmatch(
                r"\s*\$\{\{\s*steps\.[\w-]+\.outputs\.[\w-]+\s*\}\}\s*",
                value,
            ):
                continue
            tags.add("non-direct publication")
            tags.add("publication " + shape(value))
            if feature(value):
                tags.add("publication uses step")
            if re.search(r"(?i)\binputs\s*(?:\.|\[)", value):
                tags.add("publication uses input")
    for child in doc["runs"]["steps"]:
        for key in set(child) - {
            "name",
            "uses",
            "with",
            "run",
            "shell",
            "env",
            "if",
            "id",
        }:
            tags.add(
                {
                    "continue-on-error": "step tolerance",
                    "working-directory": "working directory",
                    "timeout-minutes": "timeout",
                }.get(key, "other extra step key")
            )
        scope = (
            "artifact"
            if child.get("uses", "").partition("@")[0].lower() in OPS
            else "other"
        )
        if "id" in child:
            tags.add("has local label")
        for field, value in child.items():
            if feature(str(value)):
                kind = field if field in ("if", "with", "run", "env") else "other"
                tags.add("step reference in " + kind)
                if kind == "with":
                    tags.add("step reference in " + scope + " arguments")
            if re.search(r"(?i)\binputs\s*(?:\.|\[)", str(value)):
                tags.add("input reference")
    return tags


def primary_error(d):
    trial = read(d / "trial.json")
    check(trial["exit"] == 1)
    msg = (
        verified(d / "compile.log", trial["compiler_log"])
        .split(b"\n", 1)[0]
        .decode(errors="replace")
    )
    for marker, label in [
        ("内部idやstep文脈", "internal reference"),
        ("出力は内部stepの直接参照", "published expression"),
        ("Artifact名とパスは先行", "unsupported reference origin"),
        ("呼出し条件は", "caller"),
        ("入れ子・再帰", "nested"),
        ("内部stepの境界", "internal step"),
        ("未解決のinputs/steps", "unresolved inputs"),
        ("動的・長大な入力値", "dynamic input"),
        ("matrix", "matrix"),
        ("外部再利用workflow", "external workflow"),
        ("出力", "output other"),
    ]:
        if marker in msg:
            return label
    return "other"


def composite(get, g, e, trial, d):
    idx = e["src"]
    calls = [c for c in g["edges"] if c.get("dst") == idx]
    check(calls)
    sha = g["nodes"][idx]["sha"]
    owner = get(sha)
    check(owner["runs"]["using"] == "composite")
    tags = definition(owner)
    modes = set()
    for c in calls:
        src = c["src"]
        caller = (
            "inner"
            if g["nodes"][src]["kind"] == "action"
            else "reused"
            if src
            else "root"
        )
        mode = {
            "workspace-candidate": "local",
            "external": "external",
            "submodule-candidate": "submodule",
        }.get(c.get("mode"), "other")
        modes.add(caller + "-" + mode)
        step, _ = step_at(get, g["nodes"], c)
        if "id" in step:
            tags.add("caller label")
            caller_document = get(g["nodes"][src]["sha"])
            if re.search(
                r"(?i)\bsteps\." + re.escape(str(step["id"])) + r"\.",
                str(caller_document),
            ):
                tags.add("dot reference to caller")
        if "if" in step:
            tags.add("caller guard")
        if "${{" in str(step.get("with", {})):
            tags.add("expression in call input")
        if set(step) - {"id", "if", "name", "uses", "with"}:
            tags.add("other caller key")
    if len(calls) > 1:
        tags.add("repeated call sites")
    alt = trial.get("composite")
    if not alt:
        reason = "no trial"
        included = "absent"
    else:
        check(alt["status"] == "rejected")
        reason = primary_error(d)
        extras = read(d / "extra.json")
        match = any(extras.get(c["ref"], {}).get("sha256") == sha for c in calls)
        if match:
            verified(d / "definitions" / sha, sha)
        elif any(v.get("sha256") == sha for v in extras.values()):
            tags.add("same body different reference")
        included = (
            "single" if match and len(extras) == 1 else "bundle" if match else "absent"
        )
    return reason, included, "+".join(sorted(modes)), tags


def shape(value):
    expr = re.findall(r"\$\{\{(.*?)\}\}", value, re.DOTALL)
    if not expr:
        return "literal" if "${{" not in value else "unparsed"
    if len(expr) > 1:
        return "multiple"
    if re.search(r"\|\||&&", expr[0]):
        return "logic"
    if "(" in expr[0]:
        return "function"
    if "[" in expr[0]:
        return "index"
    return "single" if value.strip() == "${{" + expr[0] + "}}" else "embedded"


def arguments(step, previous, reason):
    params = step["with"]
    key = "name" if reason in {"unresolved name", "empty candidates"} else "path"
    value = params.get(key, "")
    tags = set()
    for col in ("name", "path"):
        exprs = re.findall(r"\$\{\{(.*?)\}\}", params.get(col, ""), re.DOTALL)
        for expr in exprs:
            for pattern, category in [
                (r"\bgithub\.workspace\b", "workspace"),
                (r"\bgithub\.run_", "run metadata"),
                (r"\bgithub\.(?:sha|ref|head_ref|base_ref)\b", "revision context"),
                (r"\benv\.github_", "reserved environment"),
            ]:
                if re.search(pattern, expr, re.IGNORECASE):
                    tags.add(col + " uses " + category)
            for name in (
                "matrix",
                "env",
                "github",
                "inputs",
                "steps",
                "needs",
                "runner",
            ):
                if re.search(r"\b" + name + r"\s*(?:\.|\[)", expr, re.IGNORECASE):
                    tags.add(col + " uses " + name)
    if key == "path":
        lines = [s.strip() for s in value.splitlines() if s.strip()]
        tags.add("one line" if len(lines) == 1 else "many lines")
        quoted = sum(len(s) > 1 and s[0] == s[-1] and s[0] in ("'", '"') for s in lines)
        if quoted:
            tags.add("all quoted" if quoted == len(lines) else "some quoted")
        if re.search(r"[*?\[]", re.sub(r"\$\{\{.*?\}\}", "", value, flags=re.DOTALL)):
            tags.add("pattern marker")
        if any(s.startswith("!") for s in lines):
            tags.add("exclusion marker")
    else:
        refs = re.findall(
            r"\bsteps\.([a-z_][\w-]*)\.outputs\.([a-z_][\w-]*)", value, re.IGNORECASE
        )
        tags.add(
            "one direct output"
            if len(refs) == 1
            else "many direct outputs"
            if refs
            else "other reference"
        )
        for ref, _ in refs:
            sources = [s for s in previous if s.get("id", "").lower() == ref.lower()]
            if len(sources) != 1:
                tags.add("ambiguous source")
            elif "uses" in sources[0]:
                tags.add("action source")
                if sources[0]["uses"].lower().startswith("actions/"):
                    tags.add("official namespace source")
            elif "run" in sources[0]:
                tags.add("run source")
                if "GITHUB_OUTPUT" in sources[0]["run"]:
                    tags.add("output marker")
                    lines = [
                        line
                        for line in sources[0]["run"].splitlines()
                        if "GITHUB_OUTPUT" in line
                    ]
                    if any(
                        re.search(r"\$[\w({]", line.partition(">>")[0])
                        for line in lines
                    ):
                        tags.add("substitution near output")
                if "if" in sources[0]:
                    tags.add("conditional run")
    return shape(value), tags


def internal_site(step, prev):
    refs = []
    for col in ("path", "name"):
        raw = step.get("with", {}).get(col, "")
        if feature(raw):
            refs.append(col)
    if not refs:
        return "no step in name or path"
    sources = set()
    for col in refs:
        for ref in re.findall(
            r"\bsteps\.([a-z_][\w-]*)\.outputs\.", step["with"][col], re.IGNORECASE
        ):
            found = [s for s in prev if s.get("id", "").lower() == ref.lower()]
            if len(found) == 1:
                sources.add("run" if "run" in found[0] else "action")
    return (
        "+".join(sorted(refs)) + " from " + ("+".join(sorted(sources)) or "unresolved")
    )


def profile(store, base):
    docs = {}

    def get(h):
        check(re.fullmatch("[a-f0-9]{64}", h))
        if h not in docs:
            docs[h] = yaml.load(
                verified(store / "blobs" / h, h), Loader=yaml.CBaseLoader
            )
        return docs[h]

    graph = json.loads(verified(store / "resolved.json", GRAPH_DIGEST))
    check(read(base / "summary.json")["binary"] == COMPILER_DIGEST)
    trials = read(base / "results.json")
    check(len(graph) == 1000 and graph.keys() == trials.keys())
    check(sum(row["plain"]["status"] == "flat" for row in trials.values()) == 971)
    check(
        Counter(
            row["composite"]["status"] for row in trials.values() if "composite" in row
        )
        == {"flat": 18, "rejected": 62}
    )
    grades = Counter()
    buckets = defaultdict(list)
    roots = defaultdict(set)

    def add(category, *labels):
        buckets["/".join([category, *labels])].append((key, identity, where, kind))

    for key, e, kind, reason in sites(graph, trials, base):
        grades[reason] += 1
        roots[key].add(reason)
        g = graph[key]
        identity = g["nodes"][e["src"]]["sha"]
        where = e["site"]
        if reason in ("mapped", "rejected"):
            continue
        add("unmapped", reason)
        if reason in ("format", "contract"):
            continue
        check(kind in ("Upload", "Download"))
        add("selected", "all")
        step, prev = step_at(get, g["nodes"], e)
        if reason == "composite":
            cause, included, route, tags = composite(
                get, g, e, trials[key], base / key / "composite"
            )
            add("trial", cause, included)
            add("route", route, included)
            add("source", cause, internal_site(step, prev))
            add("catalog", included)
            if cause == "internal reference":
                attrs = step.get("with", {})
                steps_refs = [
                    shape(attrs.get(field, ""))
                    for field in ("name", "path")
                    if feature(attrs.get(field, ""))
                ]
                add("affected arguments", "+".join(sorted(steps_refs)) or "no step")
                other = any(
                    "step reference in " + field in tags
                    for field in ("run", "env", "other arguments")
                )
                extra = (
                    "working directory"
                    if "working directory" in tags
                    else "no working directory"
                )
                add(
                    "additional obstacles",
                    "other reference" if other else "no other reference",
                    extra,
                )
                if steps_refs:
                    add(
                        "run output obstacles",
                        "other reference" if other else "no other reference",
                        extra,
                    )
            if cause != "no trial":
                add("retried", included)
                if included == "absent":
                    add("unsupplied", "other trial", route)
            else:
                add("unsupplied", "no trial", route)
            for tag in tags:
                add("inside", cause, tag)
        else:
            add(
                "selected",
                "name" if reason in {"empty candidates", "unresolved name"} else "path",
            )
            form, tags = arguments(step, prev, reason)
            add("argument", reason, form)
            for tag in tags:
                add("feature", reason, tag)
    check(
        grades
        == {
            "mapped": 673,
            "rejected": 83,
            "composite": 31,
            "contract": 21,
            "format": 8,
            "quoted": 3,
            "shell notation": 1,
            "reserved environment": 1,
            "unresolved name": 3,
            "empty candidates": 1,
        }
    )
    root_grades = Counter(
        "complete"
        if r == {"mapped"}
        else "rejected"
        if r == {"rejected"}
        else "partial"
        if "mapped" in r
        else "missing"
        for r in roots.values()
    )
    check(root_grades == {"complete": 219, "partial": 6, "missing": 30, "rejected": 17})
    overlaps = Counter(
        "+".join(sorted(r - {"mapped"}))
        for r in roots.values()
        if r - {"rejected", "mapped"}
    )
    check(len(roots) == 272 and sum(overlaps.values()) == 36)
    return {
        "grades": grades,
        "roots": root_grades,
        "missing_per_root": overlaps,
        "counts": {
            label: {
                "sites": len(items),
                "roots": len({k for k, *_ in items}),
                "documents": len({h for _, h, *_ in items}),
                "unique_sites": len({(h, pos) for _, h, pos, _ in items}),
                "upload": sum(op == "Upload" for *_, op in items),
            }
            for label, items in buckets.items()
        },
    }


if __name__ == "__main__":
    try:
        result = profile(*(Path(v).resolve() for v in sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - never print a source-dependent message
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        print("aggregate unavailable", trace.tb_lineno)
        raise SystemExit(1) from None
    print(json.dumps(result, indent=2, sort_keys=True))
