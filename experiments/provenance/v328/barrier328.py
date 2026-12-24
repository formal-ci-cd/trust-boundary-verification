"""Research-only barrier projection for a closed class of generated two-run models.

This is deliberately not an SMV parser for arbitrary input. Keep actor and all
selection domains intact. Reject unexpected dependencies rather than erase them.
"""

import re
from graphlib import TopologicalSorter

BARRIER = "v328_aux_complete"
ID = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
FILE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*")
FINISHED = " in {done, failed, skipped, cancelled}"


def require(value, reason):
    if not value:
        raise ValueError(reason)


def single(step):
    require(
        not (
            step.get("path_cases")
            or step.get("path_inputs")
            or step.get("env")
            or step.get("working_directory")
        ),
        "dynamic step",
    )
    require(len(step["operations"]) == 1, "not one operation")
    return step["operations"][0]


def eligible(m, cfg):
    require(
        cfg.get("operation_outcome") is True
        and cfg.get("cache_inventory_complete")
        and cfg.get("disable_cancel_input")
        and cfg.get("require_artifact_selection")
        and cfg.get("trace_run_pair") == [0, 1]
        and cfg.get("trace_pr_placement") == "outcomes"
        and cfg.get("classify_completions")
        and not (
            set(cfg)
            - {
                "operation_outcome",
                "cache_inventory_complete",
                "disable_cancel_input",
                "require_artifact_selection",
                "trace_run_pair",
                "trace_pr_placement",
                "classify_completions",
                "runs",
                "send_write_tokens",
                "repository_visibility",
                "trace_write_scopes",
                "denied_artifact_route",
            }
        ),
        "flags",
    )
    require(
        [(x["event"], x["run"]) for x in cfg["runs"]]
        == [("pull_request", "run0"), ("workflow_run", "run1")]
        and cfg["runs"][0]["fork"]
        and cfg["runs"][1]["workflow_present"],
        "scenario",
    )
    require(
        m["require_artifact_selection"]
        and m["disable_cancel_input"]
        and m["run_pair"]["denied_artifact_route"]["rule"]
        == cfg["denied_artifact_route"],
        "map",
    )
    ir = m["ir"]
    require(
        [x["code"] for x in ir["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostic",
    )
    jobs = ir["jobs"]
    require(len(ir["workflows"]) == 2, "two workflows")
    source, target = ir["workflows"]
    require(
        not source["concurrency"]
        and not target["concurrency"]
        and [t["event"] for t in source["triggers"]] == ["pull_request"]
        and [t["event"] for t in target["triggers"]] == ["workflow_run"]
        and target["triggers"][0]["upstream_names"] == [source["name"]]
        and target["triggers"][0]["activities"] == ["completed"],
        "triggers",
    )
    require(len(target["jobs"]) == 1, "single receiver")
    reader = jobs[target["jobs"][0]]
    require(len(reader["steps"]) == 1 and not reader["needs"], "consumer effects")
    get = single(reader["steps"][0])
    require(
        get["kind"] == "Download"
        and get.get("authenticated")
        and get["upstream"]
        and "collection" not in get
        and FILE.fullmatch(get["name"]),
        "individual reception",
    )
    require(get["name"] == cfg["denied_artifact_route"]["name"], "observed name")
    return _helpers(m, source, jobs, get["name"])


def _helpers(m, source, jobs, observed):
    for job in jobs:
        require(
            not any(
                job.get(k)
                for k in (
                    "matrix",
                    "matrix_conditions",
                    "env",
                    "outputs",
                    "max_parallel",
                    "fail_fast",
                    "unresolved_call",
                    "call_gates",
                    "call_completion",
                )
            )
            and job["id"] == job["original_id"]
            and job["runner_os"] == "Linux",
            "job profile",
        )
    owners = {}
    saved = {}
    for i in source["jobs"]:
        for s, step in enumerate(jobs[i]["steps"]):
            op = single(step)
            if op["kind"] == "Program":
                code = op["program"]["instructions"]
                require(
                    len(code) == 1
                    and "Write" in code[0]
                    and all(
                        "Literal" in code[0]["Write"][key] for key in ("path", "value")
                    ),
                    "not a local write",
                )
                continue
            require(
                op["kind"] == "Upload"
                and not op.get("raw_file")
                and FILE.fullmatch(op["name"]),
                "not a static upload",
            )
            owners.setdefault(op["name"].casefold(), []).append(i)
            saved[i, s] = op["name"]
    require(
        all(not o["cache"] and not o.get("initial", False) for o in m["objects"])
        and {(o["job"], o["step"]): o["name"] for o in m["objects"]} == saved,
        "storage",
    )
    core = {i for (i, _), n in saved.items() if n == observed}
    require(
        core and all(saved[i, s] == observed for i, s in saved if i in core), "core"
    )
    helpers = set(source["jobs"]) - core
    require(helpers, "no helper")
    ids = {jobs[i]["id"] for i in helpers}
    require(
        all(not ids.intersection(jobs[i]["needs"]) for i in core), "helper dependency"
    )
    graph = TopologicalSorter()
    for i in helpers:
        job = jobs[i]
        require(
            not job["condition"]
            and set(job["needs"]) <= ids
            and len(job["steps"]) == 2,
            "helper controls",
        )
        graph.add(job["id"], *job["needs"])
        w, u = job["steps"]
        require(
            not any(s["condition"] or s["continue_on_error"] for s in (w, u)),
            "helper step guard",
        )
        write, put = single(w), single(u)
        require(
            write["kind"] == "Program"
            and put["kind"] == "Upload"
            and not put["overwrite"]
            and len(owners[put["name"].casefold()]) == 1,
            "isolated helper",
        )
        path = write["program"]["instructions"][0]["Write"]["path"]["Literal"]
        require(
            FILE.fullmatch(path) and put["paths"] == ["/workspace/" + path],
            "helper file",
        )
    list(graph.static_order())
    return helpers


def queries(m):
    names = ["no_denied_artifact_restored"] + [
        k for k in sorted(m["properties"]) if k.startswith("no_denied_outcome_")
    ]
    require(len(names) == 27, "unexpected properties")
    return {k: m["properties"][k] for k in names}


def project(m, cfg, model, props):
    helpers = eligible(m, cfg)
    text = model.decode()
    allowed = queries(m)
    for key in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        allowed[key] = m["properties"][key]
    require(
        props and BARRIER not in text and props.items() <= allowed.items(),
        "unregistered formula",
    )
    return _slice(m, text, props, helpers)


def _slice(m, text, props, helpers):
    # Internal only: eligibility, approved formulas and binding are checked by the caller.
    require(props and BARRIER not in text and helpers, "projection inputs")
    core, sep, tail = text.partition("CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "tail"
    )
    for k, v in props.items():
        require(text.count(f"CTLSPEC NAME {k} := {v};\n") == 1, k)
    fields = m["variables"]
    header, sections = core.split("\nFROZENVAR\n", 1)
    require(
        header.startswith("-- Rust YAML-to-SMV:")
        and header.splitlines()[1] == "MODULE main"
        and len(header.splitlines()) == 3
        and header.splitlines()[2].startswith("CONSTANTS "),
        "preamble",
    )
    decl, definitions = sections.split("\nDEFINE\n")
    frozen, rest = decl.split("\nIVAR\n")
    ivar, mutable = rest.split("\nVAR\n")
    for section, kind in ((frozen, "FROZENVAR"), (ivar, "IVAR"), (mutable, "VAR")):
        require(
            section.splitlines()
            == [
                f"  {n} : {v['domain']};"
                for n, v in sorted(fields.items())
                if v["kind"] == kind
            ],
            kind,
        )
    defs, after = definitions.split("\nASSIGN\n")
    defs, pre, initial = defs.partition("\nINIT ")
    require(pre, "initial domain")
    initial = ("INIT " + initial).splitlines()
    definitions = {}
    for line in defs.splitlines():
        name, rhs = line.strip().split(" := ", 1)
        require(
            ID.fullmatch(name)
            and name not in fields
            and name not in definitions
            and rhs.endswith(";"),
            "define",
        )
        definitions[name] = line
    block, pre, rest = after.partition("\nTRANS ")
    require(pre, "transition constraints")
    pattern = re.compile(
        r"  init\((\w+)\) := [^\n]+;\n  next\(\1\) := case\n(?:    [^\n]+;\n)+  esac;\n"
    )
    blocks = {v[1]: v[0] for v in pattern.finditer(block + "\n")}
    require(
        "".join(blocks.values()) == block + "\n"
        and blocks.keys() == {n for n, v in fields.items() if v["kind"] == "VAR"},
        "assignment coverage",
    )
    constraints = []
    dropped = set()
    for line in initial:
        require(
            line.startswith("INIT ")
            and not (set(ID.findall(line)) & (blocks.keys() | definitions.keys())),
            "initial control",
        )
    for line in ("TRANS " + rest).splitlines():
        require(line.startswith("TRANS "), "constraint format")
        g = re.fullmatch(r"TRANS (actor|cancel_job) = (\d+) -> (.+)", line)
        if g and int(g[2]) - 1 in helpers:
            h = int(g[2]) - 1
            allowed = (
                f"(pc_j{h} = waiting | pc_j{h} = s0 | pc_j{h} = s1)"
                if g[1] == "actor"
                else f"!(pc_j{h}{FINISHED})"
            )
            require(g[3] == allowed, "schedule constraint")
            dropped.add((g[1], h))
        else:
            constraints.append(line)
    require(
        "TRANS cancel_job = 0" in constraints and len(dropped) == 2 * len(helpers),
        "scheduler",
    )
    group = " & ".join(f"pc_j{i}" + FINISHED for i in m["ir"]["workflows"][0]["jobs"])
    remaining = " & ".join(
        [
            f"pc_j{i}" + FINISHED
            for i in m["ir"]["workflows"][0]["jobs"]
            if i not in helpers
        ]
        + [BARRIER]
    )
    private = {
        k
        for k in fields
        if re.search(r"_j(\d+)(?:_|$)", k)
        and int(re.search(r"_j(\d+)(?:_|$)", k)[1]) in helpers
    }
    private_objects = {o["id"] for o in m["objects"] if o["job"] in helpers}
    private.update(
        k
        for k in fields
        if any(k == n or k.startswith(n + "_") for n in private_objects)
    )

    def visible(line):
        x = line.replace(group, remaining)
        for i in helpers:
            x = re.sub(rf"\bpc_j{i} = (?:failed|cancelled)\b", "FALSE", x)
        require(not set(ID.findall(x)).intersection(private), "unprojected helper")
        require(
            not any(int(v) - 1 in helpers for v in re.findall(r"\bactor = (\d+)\b", x)),
            "helper-specific actor",
        )
        return x

    support = blocks.keys() | definitions.keys()
    keep = {}

    def gather(s):
        work = set(ID.findall(s)) & support
        while work:
            k = work.pop()
            if k in keep:
                continue
            keep[k] = visible((blocks if k in blocks else definitions)[k])
            work.update((set(ID.findall(keep[k])) & support) - keep.keys())

    for f in props.values():
        gather(f)
    constraints = [visible(line) for line in constraints]
    for line in constraints:
        gather(line)
    require("untrusted_saved" not in keep, "global observer")
    lines = [header, "FROZENVAR", frozen, "IVAR", ivar, "VAR"]
    lines.extend(f"  {n} : {fields[n]['domain']};" for n in blocks if n in keep)
    lines.extend([f"  {BARRIER} : boolean;", "DEFINE"])
    lines.extend(keep[k] for k in definitions if k in keep)
    lines.extend(initial)
    lines.extend(
        [
            "ASSIGN",
            f"  init({BARRIER}) := FALSE;",
            f"  next({BARRIER}) := {BARRIER} | (actor = {min(helpers) + 1});",
        ]
    )
    lines.extend(keep[k].rstrip() for k in blocks if k in keep)
    lines.extend(constraints)
    suffix = "CTLSPEC FALSE;\n" + "".join(
        f"CTLSPEC {value};\n" for value in props.values()
    )
    return (
        (core + suffix).encode(),
        ("\n".join(lines) + "\n" + suffix).encode(),
        {
            "helpers": len(helpers),
            "before": len(blocks),
            "after": len(blocks.keys() & keep.keys()) + 1,
        },
    )
