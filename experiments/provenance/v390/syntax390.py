"""Lexical shape counts, never expressions, for the seven fixed v384 roots."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v384"))
from coverage384 import blobs, catalogue, check, cohort, routes, step_at

# All emitted labels below come from fixed categories, never from raw identifiers.
WORD = r"[a-z_][a-z0-9_-]*"
REF = rf"{WORD}(?:\.{WORD}|\[\s*'[^']+'\s*\])+"
INPUT = re.compile(r"(?i)\binputs(?:\.([a-z_][a-z0-9_-]*)|\[\s*'([a-z0-9_-]+)'\s*\])?")
STRING = re.compile(r"'(?:[^']|'')*'")
CONTEXTS = {
    "inputs": "input",
    "env": "environment",
    "runner": "runner",
    "matrix": "matrix",
    "github": "workflow",
    "needs": "upstream",
    "job": "job",
    "strategy": "strategy",
    "vars": "variable",
    "secrets": "restricted context",
}


def split(raw):
    """Return expression bodies and whether they occupy the entire scalar."""
    bodies = []
    pos = 0
    while (start := raw.find("${{", pos)) >= 0:
        i = start + 3
        quoted = False
        while i < len(raw):
            if raw[i] == "'":
                if quoted and raw.startswith("''", i):
                    i += 2
                    continue
                quoted = not quoted
            if not quoted and raw.startswith("}}", i):
                bodies.append(raw[start + 3 : i].strip())
                pos = i + 2
                break
            i += 1
        else:
            return [], "unknown"
    if not bodies:
        return [], "fixed"
    if len(bodies) > 1:
        return bodies, "multiple"
    whole = raw.lstrip().startswith("${{") and not raw[pos:].strip()
    return bodies, "single" if whole else "embedded"


def contexts(t):
    text = STRING.sub(" # ", t).lower()
    kinds = {
        label
        for root, label in CONTEXTS.items()
        if re.search(r"(?<![\w.-])" + root + r"\s*[.\[]", text)
    }
    if re.search(r"(?<![\w.-])steps\s*[.\[]", text):
        if re.search(r"\bsteps\." + WORD + r"\.outputs\b", text):
            kinds.add("step output")
        elif re.search(r"\bsteps\." + WORD + r"\.(outcome|conclusion)\b", text):
            kinds.add("step status")
        else:
            kinds.add("step other")
    if re.search(r"\b(?:success|always|failure|cancelled)\s*\(", text):
        kinds.add("status test")
    return "+".join(sorted(kinds)) or "no recognized context"


def shape(body):
    clean = STRING.sub("#", body).strip()
    if re.fullmatch(r"(?i)(true|false)", clean):
        return "boolean"
    if re.fullmatch(r"(?i)(success|failure|always|cancelled)\s*\(\s*\)", clean):
        return "status alone"
    if "&&" in clean or "||" in clean:
        return (
            "both logical operators"
            if "&&" in clean and "||" in clean
            else "conjunction"
            if "&&" in clean
            else "disjunction"
        )
    if re.search(r"\b\w+\s*\(", clean):
        return "function"
    if re.search("==|!=", clean):
        if "#" in clean:
            return "string comparison"
        if re.search(r"(?i)\b(true|false)\b", clean):
            return "boolean comparison"
        return "other comparison"
    if re.fullmatch(REF, body, re.IGNORECASE):
        return "direct"
    if re.fullmatch(r"!\s*" + REF, body, re.IGNORECASE):
        return "direct negation"
    return "other"


def condition(raw):
    spans, form = split(raw)
    if form not in ("fixed", "single"):
        return form + " wrapper", "unchecked"
    body = raw.strip() if not spans else spans[0]
    return shape(body), contexts(body)


def caller_condition(raw):
    if raw is None:
        return "absent"
    parts, form = split(raw)
    body = parts[0] if form == "single" else raw.strip()
    draft = r"github\.event\.pull_request\.draft"
    bools = "(?:true|false)"
    if len(body.encode()) <= 256 and re.fullmatch(
        rf"{bools}|!?\s*{draft}|{draft}\s*(?:==|!=)\s*{bools}|{bools}\s*(?:==|!=)\s*{draft}",
        body,
    ):
        return "supported form"
    return "other condition"


def operand_family(raw):
    parts, form = split(raw)
    body = parts[0] if form == "single" else raw.strip()
    peeled = STRING.sub("#", body)
    if "&&" in peeled or "||" in peeled:
        return "compound"
    if re.fullmatch(r"(?i)(success|failure|always|cancelled)\s*\(\s*\)", body):
        return "status"
    if re.search(r"==|!=", peeled):
        op = "inequality" if "!=" in peeled else "equality"
        words = STRING.findall(body)
        if words:
            typ = (
                "empty string"
                if words == ["''"]
                else "boolean-shaped string"
                if len(words) == 1 and words[0].lower() in ("'true'", "'false'")
                else "other string"
            )
        else:
            typ = "unquoted"
        return op + " " + typ
    return "direct or other"


def matrix_source(caller, c, body):
    if not c["site"].startswith("jobs."):
        return "outside workflow", "unknown"
    owner = c["site"].removeprefix("jobs.").rsplit(".steps[", 1)[0]
    strategy = caller["jobs"][owner].get("strategy", {})
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    if not isinstance(matrix, dict):
        return ("non-mapping" if matrix is not None else "absent"), "unknown"
    if "${{" in str(matrix):
        return "mapping with expression", "unknown"
    if set(matrix) == {"include"}:
        kind = "literal include only"
    elif "include" in matrix or "exclude" in matrix:
        kind = "literal axes with adjustments"
    else:
        kind = "literal axes"
    dot = re.fullmatch(r"matrix\.(" + WORD + r")", body, re.IGNORECASE)
    bracket = re.fullmatch(r"matrix\[\s*'([a-z0-9_-]+)'\s*\]", body, re.IGNORECASE)
    if not dot and not bracket:
        return kind, "other form"
    field = (dot or bracket)[1]
    prefix = "dot" if dot else "fixed index"
    items = matrix.get("include")
    if field not in ("include", "exclude") and isinstance(matrix.get(field), list):
        found = "explicit axis"
    elif isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
        present = sum(field in item for item in items)
        found = (
            "all include rows"
            if present == len(items)
            else "some include rows"
            if present
            else "not seen"
        )
    else:
        found = "not seen"
    return kind, prefix + " " + found


def observer(caller, c, label):
    if c["site"].startswith("jobs."):
        owner = c["site"].removeprefix("jobs.").rsplit(".steps[", 1)[0]
        area = caller["jobs"][owner]
    else:
        area = caller
    raw = str(area)
    if re.search(r"(?i)\bsteps\s*\.\s*" + re.escape(label) + r"\s*[.\[]", raw):
        return "dot use"
    if re.search(r"(?i)\bsteps\s*(?:\[|\)|,|\}\})", raw):
        return "ambiguous use"
    return "no dot use seen"


def usage(doc, key):
    found = set()
    for s in doc["runs"]["steps"]:
        for k, v in s.items():
            for hit in INPUT.finditer(str(v)):
                name = hit[1] or hit[2]
                if name is None:
                    found.add("uncertain")
                elif name.lower() == key.lower():
                    found.add(
                        {
                            "run": "shell",
                            "if": "guard",
                            "env": "environment",
                            "with": "argument",
                            "working-directory": "directory",
                        }.get(k, "other")
                    )
    return "+".join(sorted(found)) if found else "not seen"


def analyze(store, base):
    summary = Counter()
    bins = defaultdict(Counter)
    roots = defaultdict(set)
    documents = defaultdict(set)

    def note(section, label):
        bins[section][role + " / " + label] += 1
        roots[section + " / " + label].add(root)
        documents[section + " / " + label].add(digest)

    for root, (_, g, _, _, targets) in enumerate(cohort(store, base)):
        summary["roots"] += 1
        summary["positions"] += len(targets)
        get = blobs(store, {})
        wanted = set()
        parents = {e["src"] for e, _, _ in targets}
        for e, _, _ in targets:
            routes(g, e, wanted)
        target_refs = {e["ref"] for e in g["edges"] if e.get("dst") in parents}
        specs = catalogue(g, get, wanted)
        check(len(specs) == (1 if targets[0][2] == "workspace" else 2))
        for name, spec in sorted(specs.items()):
            digest = spec["sha256"]
            doc = get(digest)
            role = (
                "intermediate"
                if name not in target_refs
                else "local"
                if name.startswith("./")
                else "nested"
            )
            summary["definitions"] += 1
            note("role", "all")
            internal = doc["runs"]["steps"]
            for i, step in enumerate(internal):
                if "if" not in step:
                    continue
                kind, ref = condition(step["if"])
                summary["internal conditions"] += 1
                note("internal if", kind + " / " + ref)
                note("if operands", ref + " / " + operand_family(step["if"]))
                if ref == "environment":
                    marker = any(
                        "GITHUB_ENV" in item.get("run", "") for item in internal[:i]
                    )
                    note(
                        "environment condition",
                        "earlier environment marker" if marker else "no earlier marker",
                    )
                guarded = (
                    "run"
                    if "run" in step
                    else "child"
                    if step.get("uses") in wanted
                    else "action"
                )
                note("guarded step", guarded + " / " + kind)
                if any("working-directory" in v for v in internal):
                    note("with directory", kind + " / " + ref)
            for c in g["edges"]:
                if c["kind"] != "action" or c["ref"] != name:
                    continue
                summary["calls"] += 1
                s, _ = step_at(get, g["nodes"], c)
                guard = caller_condition(s.get("if"))
                extras = set(s) - {"name", "if", "with", "uses"}
                if "if" in s:
                    summary["caller conditions"] += 1
                    note("caller if", " / ".join(condition(s["if"])))
                caller = get(g["nodes"][c["src"]]["sha"])
                if "id" in s:
                    note("call label", observer(caller, c, s["id"]))
                note(
                    "caller rule",
                    guard + (" and extra keys" if extras else " and ordinary keys"),
                )
                for field in extras:
                    note(
                        "extra",
                        {
                            "id": "label",
                            "env": "environment",
                            "continue-on-error": "tolerance",
                            "timeout-minutes": "timeout",
                        }.get(field, "other"),
                    )
                args = s.get("with", {})
                if not args:
                    summary["calls without arguments"] += 1
                for key, raw in args.items():
                    summary["argument values"] += 1
                    pieces, form = split(raw)
                    if form == "fixed":
                        summary["fixed arguments"] += 1
                        continue
                    summary["dynamic arguments"] += 1
                    part = shape(pieces[0]) if form == "single" else form
                    scope = contexts(" ".join(pieces))
                    label = part + " / " + scope
                    note("dynamic argument", label)
                    if scope == "matrix":
                        source, membership = matrix_source(caller, c, pieces[0])
                        note("matrix source", part + " / " + source)
                        note("matrix field", part + " / " + membership)
                        note(
                            "matrix call",
                            part
                            + " / "
                            + ("extra keys" if extras else "ordinary keys"),
                        )
                        note("matrix recipient", part + " / " + usage(doc, key))
                    note("dynamic use", scope + " / " + usage(doc, key))
    check(
        summary["roots"] == 7
        and summary["positions"] == 10
        and summary["definitions"] == 10
    )
    check(
        summary["calls"] == 19
        and summary["argument values"] == 51
        and summary["fixed arguments"] == 27
    )
    return {
        "inventory": summary,
        "occurrences": bins,
        "roots": {k: len(v) for k, v in roots.items()},
        "definitions": {k: len(v) for k, v in documents.items()},
    }


if __name__ == "__main__":
    try:
        result = analyze(*(Path(p).resolve() for p in sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - do not print data-dependent error messages
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        print("aggregate unavailable", trace.tb_lineno)
        raise SystemExit(1) from None
    print(json.dumps(result, sort_keys=True, indent=2))
