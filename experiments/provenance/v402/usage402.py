"""Static syntax only. Output keys are from fixed categories and contain no input names."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v390"))
sys.path.insert(0, str(V / "v384"))
from coverage384 import blobs
from shapes378 import (
    GRAPH_DIGEST,
    check,
    composite,
    profile,
    read,
    sites,
    step_at,
    verified,
)
from syntax390 import (
    STRING,
    WORD,
    caller_condition,
    condition,
    contexts,
    operand_family,
    shape,
    split,
    usage,
)

FIELDS = re.compile(r"(?i)(?<![\w.-])steps\b((?:\s*\.\s*" + WORD + r")*)")
QUOTED = re.compile(r"\[\s*'([A-Za-z0-9_-]+)'\s*\]")
SAFE_NAME = re.compile(WORD, re.IGNORECASE)
DIRECT = re.compile(r"steps\.(" + WORD + r")\.outputs\.(" + WORD + r")", re.IGNORECASE)
OS_IF = re.compile(r"runner\.os\s*==\s*'(Linux|macOS|Windows)'")
REF_EQ = re.compile(r"github\.ref\s*==\s*'(?:[^']|'')*'")
ANY_STEPS = re.compile(r"(?i)(?<![\w.-])steps(?![\w-])")
STEPS_TEXT = re.compile(r"(?i)\bsteps\s*(?:\.|\[|\)|\}\}|,)")
ACTION_ID = re.compile(
    r"(?i)\bgithub_action\b|\bgithub\s*(?:\[|\)|,|\}\}|\.\s*action\b)"
)


def prior(store, base):
    check(profile(store, base) == read(V / "v378/summary.json"))
    trials = read(base / "results.json")
    graph = json.loads(verified(store / "resolved.json", GRAPH_DIGEST))
    included = Counter()
    supplied = set()
    selected = defaultdict(list)
    get = blobs(store, {})
    for key, e, _, label in sites(graph, trials, base):
        if label != "composite":
            continue
        g = graph[key]
        reason, mode, _, _ = composite(get, g, e, trials[key], base / key / "composite")
        if mode == "absent":
            continue
        included[reason] += 1
        supplied.add(key)
        if reason in ("caller", "published expression"):
            check(mode == "single")
            selected[key, e["src"], reason].append(e)
    check(
        included == {"internal reference": 16, "caller": 2, "published expression": 3}
    )
    check(
        len(supplied) == 13 and len(selected) == len({k for k, _, _ in selected}) == 3
    )
    for (k, idx, reason), targets in selected.items():
        g = graph[k]
        doc = get(g["nodes"][idx]["sha"])
        calls = [c for c in g["edges"] if c.get("dst") == idx]
        extra = read(base / k / "composite/extra.json")
        check(
            calls
            and all(extra[c["ref"]]["sha256"] == g["nodes"][idx]["sha"] for c in calls)
        )
        consumers = []
        for c in calls:
            step, prior_steps = step_at(get, g["nodes"], c)
            check(g["nodes"][c["src"]]["kind"] == "workflow")
            caller = get(g["nodes"][c["src"]]["sha"])
            owner = c["site"].removeprefix("jobs.").rsplit(".steps[", 1)[0]
            job = caller["jobs"][owner]
            check(job["steps"][len(prior_steps)] == step)
            consumers.append((job, len(prior_steps)))
        yield reason, doc, consumers, len(targets), g["nodes"][idx]["sha"]


def expressions(value, guard=False):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from expressions(k)
            yield from expressions(v, k == "if")
    elif isinstance(value, list):
        for elem in value:
            yield from expressions(elem)
    elif isinstance(value, str):
        chunks, form = split(value)
        if form == "unknown":
            yield None
        elif form == "fixed" and guard:
            yield value
        else:
            yield from chunks


def observation(job, i, declared):
    steps = job["steps"]
    label = steps[i].get("id", "").lower()
    names = [s["id"].lower() for s in steps if "id" in s]
    observed = set()
    if label and (not SAFE_NAME.fullmatch(label) or names.count(label) != 1):
        observed.add("ambiguous label")
    for expr in expressions([steps[i + 1 :], job.get("outputs", {})]):
        if expr is None:
            observed.add("incomplete expression")
            continue
        body = STRING.sub("#", QUOTED.sub(r".\1", expr)).lower()
        for hit in FIELDS.finditer(body):
            path = [s.strip() for s in hit[1].split(".")[1:]]
            if not path:
                observed.add("dynamic or collection")
                continue
            if path[0] != label:
                if path[0] not in names:
                    observed.add("unresolved step")
                continue
            if len(path) == 1:
                observed.add("whole step or dynamic field")
            elif path[1] in ("outcome", "conclusion"):
                observed.add("status")
            elif path[1] == "outputs" and len(path) > 2:
                observed.add(
                    "declared output" if path[2] in declared else "other output"
                )
            elif path[1] == "outputs":
                observed.add("whole outputs or dynamic key")
            else:
                observed.add("other step field")
    return observed or {"no caller reference seen"}


def form(raw):
    pieces, kind = split(raw)
    context = contexts(" ".join(pieces)) if pieces else "no expression"
    return (shape(pieces[0]) if kind == "single" else kind) + " / " + context


def whole_job(job):
    unknown = False
    for expr in expressions(job):
        if expr is None:
            unknown = True
        elif ANY_STEPS.search(STRING.sub("#", expr)):
            return "step context"
    return "incomplete" if unknown else "no step context"


def branch(raw):
    pieces, kind = split(raw)
    body = pieces[0] if kind == "single" else raw.strip()
    if OS_IF.fullmatch(body):
        return "supported OS form"
    if REF_EQ.fullmatch(body):
        return "ref direct string equality"
    text = STRING.sub("#", body).lower()
    for name, category in (
        ("runner.os", "OS"),
        ("runner.arch", "architecture"),
        ("github.event_name", "event kind"),
        ("github.event", "event field"),
        ("github.ref", "ref"),
        ("github.ref_name", "ref component"),
        ("github.repository", "repository"),
        ("github.actor", "actor"),
        ("github.workflow", "workflow"),
    ):
        if re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])", text):
            return category + " / " + operand_family(raw)
    return "other / " + operand_family(raw)


def runner(value):
    if not isinstance(value, str):
        return "structured or missing"
    if "${{" in value:
        return "dynamic / " + form(value)
    if value.startswith(("ubuntu-", "windows-", "macos-")):
        return "fixed recognized label"
    return "other fixed"


def classify(doc, calls):
    result = defaultdict(Counter)

    def inc(area, category):
        result[area][category] += 1

    outputs = doc.get("outputs", {})
    origins = []
    source_ids = [s["id"].lower() for s in doc["runs"]["steps"] if "id" in s]
    for spec in outputs.values():
        raw = spec.get("value", "")
        parts, mode = split(raw)
        direct = DIRECT.fullmatch(parts[0]) if mode == "single" else None
        known = direct and source_ids.count(direct[1].lower()) == 1
        inc("output syntax", form(raw))
        origins.append("direct unique step" if known else "not direct or ambiguous")
        inc("output origin", origins[-1])
    for s in doc["runs"]["steps"]:
        if "if" in s:
            inc("internal conditions", " / ".join(condition(s["if"])))
            if condition(s["if"])[1] == "runner":
                inc("runner only", branch(s["if"]))
        for key in ("with", "run", "env", "working-directory"):
            for expr in expressions(s.get(key)):
                if expr and "input" in contexts(expr).split("+"):
                    inc("input references", key + " / " + shape(expr))
        if "GITHUB_ENV" in s.get("run", ""):
            inc("body markers", "environment file")
        if "GITHUB_OUTPUT" in s.get("run", ""):
            inc("body markers", "output file")
    for job, i in calls:
        s = job["steps"][i]
        label = "explicit" if "id" in s else "anonymous"
        inc("caller identity", label)
        inc(
            "output declarations by caller",
            label + (" / declares" if outputs else " / absent"),
        )
        for origin in origins:
            inc("output origins by caller", label + " / " + origin)
        inc("job expressions", label + " / " + whole_job(job))
        inc(
            "job text",
            label
            + (
                " / steps marker"
                if STEPS_TEXT.search(str(job))
                else " / no steps marker"
            ),
        )
        inc(
            "identity markers",
            label
            + (" / potential" if ACTION_ID.search(str([job, doc])) else " / none"),
        )
        inc("caller runner", runner(job.get("runs-on")))
        inc("caller guard", caller_condition(s.get("if")))
        if "if" in s:
            inc("caller if", label + " / " + " / ".join(condition(s["if"])))
            inc("caller operand", branch(s["if"]))
        if set(s) - {"uses", "name", "with", "if", "id"}:
            inc("caller extra keys", "other")
        for seen in observation(job, i, {k.lower() for k in outputs}):
            inc("downstream", label + " / " + seen)
        for key, raw in s.get("with", {}).items():
            inc("caller argument", form(raw))
            if "${{" in raw:
                inc("dynamic reference location", usage(doc, key))
    return result


def report(store, base):
    counts = defaultdict(Counter)
    unique = defaultdict(set)
    for reason, doc, calls, n, h in prior(store, base):
        new = h not in unique[reason]
        unique[reason].add(h)
        size = counts["inventory"]
        size[reason + " roots"] += 1
        size[reason + " sites"] += n
        size[reason + " calls"] += len(calls)
        size[reason + " declarations per root"] += len(doc.get("outputs", {}))
        if new:
            size[reason + " distinct declarations"] += len(doc.get("outputs", {}))
        for area, tally in classify(doc, calls).items():
            counts[reason + " / " + area].update(tally)
    for reason, docs in unique.items():
        counts["inventory"][reason + " distinct bodies"] = len(docs)
    return counts


if __name__ == "__main__":
    try:
        result = report(*(Path(v).resolve() for v in sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - never emit private text or paths
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        print("aggregate unavailable", trace.tb_lineno)
        raise SystemExit(1) from None
    print(json.dumps(result, sort_keys=True, indent=2))
