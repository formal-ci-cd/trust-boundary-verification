"""Offline syntax-only contrast. Only predefined categories and aggregate counts leave the worker."""

import json
import os
import re
import resource
import subprocess
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v378"))
from shapes378 import (
    GRAPH_DIGEST,
    check,
    definition,
    profile,
    read,
    sites,
    source,
    step_at,
    verified,
)

# Only the candidate may change. Keep cohort selection anchored to the original maps.
COMPILER = os.environ.get(
    "TBV384_COMPILER_SHA256",
    "4050f8e22c8b9333c9335644e8eeffe1574a05310ea807a24469921fb752e1f5",
)
ARMS = ("none", "previous", "augmented", "route_only")
WORKFLOWS = "70003d413c4e1218f3673584e83ccf17760d203f79f55edb680efc1b68d34608"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
FLAGS = [
    "compile",
    "./input.yml",
    "--no-job-limit",
    "--share-cache-save-guards",
    "--constrain-cache-priority",
    "--trace-object-receipts",
    "--trace-member-receipts",
    "--abstract-cache-dirs",
    "--path-model",
    "external",
    "--output",
    "model.smv",
    "--assume-upload-input",
]
FLATTEN = (
    b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n"
)


class Unavailable(Exception):
    """Only fixed categories raised by our structural checks."""


def local(ref):
    return ref.startswith("./") and all(
        part not in (".", "..") and re.fullmatch(r"[A-Za-z0-9_.-]+", part)
        for part in ref[2:].split("/")
    )


def cohort(store, base):
    check(profile(store, base) == read(V / "v378/summary.json"))
    graphs = json.loads(verified(store / "resolved.json", GRAPH_DIGEST))
    history = read(base / "results.json")
    workflows = json.loads(verified(store / "workflows.json", WORKFLOWS))
    check(graphs.keys() == workflows.keys())
    selected = defaultdict(list)
    for key, e, op, status in sites(graphs, history, base):
        if status != "composite":
            continue
        g = graphs[key]
        old = (
            read(base / key / "composite/extra.json")
            if "composite" in history[key]
            else {}
        )
        calls = [c for c in g["edges"] if c.get("dst") == e["src"]]
        if any(
            old.get(c["ref"], {}).get("sha256") == g["nodes"][e["src"]]["sha"]
            for c in calls
        ):
            continue
        local_calls = {
            c["mode"] == "workspace-candidate" and c["src"] == 0 for c in calls
        }
        check(len(local_calls) == 1)
        selected[key].append((e, op, "workspace" if True in local_calls else "nested"))
    check(
        len(selected) == 7
        and Counter(mode for items in selected.values() for _, _, mode in items)
        == {"workspace": 7, "nested": 3}
    )
    for key, targets in sorted(selected.items()):
        check(len({mode for _, _, mode in targets}) == 1)
        yield base / key, graphs[key], workflows[key], history[key], targets


def workflow_files(g, d):
    # Same workflow names and CLI arguments as the original fixed arm. No command from YAML.
    files = {"input.yml": g["nodes"][0]["sha"]}
    refs = {}
    root = g["nodes"][0]
    for e in g["edges"]:
        if e["kind"] != "workflow" or e["status"] != "ok":
            continue
        node = g["nodes"][e["dst"]]
        blob = node["sha"]
        origin = (node["repo"], node["commit"])
        filename = Path(node["path"]).name
        check(filename.endswith((".yml", ".yaml")) and "\\" not in filename)
        if origin != (root["repo"], root["commit"]):
            filename = f"external/{node['repo']}/{node['commit']}/" + filename
        check(files.setdefault(filename, blob) == blob)
        if e["mode"] == "external":
            check(refs.setdefault(e["ref"], filename) == filename)
    flags = FLAGS.copy()
    for ref, filename in sorted(refs.items()):
        flags.extend(["--workflow-source", ref + "=" + filename])
    check(flags == read(d / "plain/trial.json")["flags"])
    return files, flags


def routes(g, e, wanted, seen=()):
    idx = e["src"]
    if g["nodes"][idx]["kind"] == "workflow":
        return [source(g, e)]
    if idx in seen or len(seen) >= 9:
        raise Unavailable("cycle or depth")
    out = []
    for c in g["edges"]:
        if c.get("dst") != idx:
            continue
        wanted.add(c["ref"])
        for prefix in routes(g, c, wanted, seen + (idx,)):
            out.append(
                prefix
                + " -> "
                + c["ref"]
                + "#"
                + g["nodes"][idx]["sha"]
                + "."
                + e["site"]
            )
    if not out:
        raise Unavailable("no fixed caller")
    return out


def blobs(store, digests):
    cache = {}

    def get(h):
        check(re.fullmatch("[0-9a-f]{64}", h))
        if h not in cache:
            raw = verified(store / "blobs" / h, h)
            digests[h] = raw
            cache[h] = yaml.load(raw, Loader=yaml.CBaseLoader)
        return cache[h]

    return get


def catalogue(g, get, refs):
    out = {}
    for name in sorted(refs):
        is_local = name.startswith("./")
        if is_local and not local(name):
            raise Unavailable("local syntax")
        calls = [e for e in g["edges"] if e["kind"] == "action" and e["ref"] == name]
        if not calls or any(e.get("status") != "ok" for e in calls):
            raise Unavailable("unresolved caller")
        origins = set()
        for call in calls:
            step_at(get, g["nodes"], call)
            node = g["nodes"][call["dst"]]
            if not re.fullmatch(r"[a-f0-9]{40}", node["commit"]):
                raise Unavailable("revision")
            if get(node["sha"]).get("runs", {}).get("using") != "composite":
                raise Unavailable("non composite")
            expected = "workspace-candidate" if is_local else "external"
            if call.get("mode") != expected:
                raise Unavailable("other binding")
            origins.add((node["repo"], node["commit"], node["path"], node["sha"]))
        if len(origins) != 1:
            raise Unavailable("ambiguous binding")
        [(_, _, _, h)] = origins
        spec = {"path": "definitions/" + h, "sha256": h}
        if is_local:
            spec["assume_workspace_snapshot"] = True
        out[name] = spec
    return out


def classify(log):
    head = log.partition(b"\n")[0].decode(errors="replace")
    for token, reason in [
        ("assume_workspace_snapshot", "snapshot requirement"),
        ("固定参照が必要", "reference"),
        ("呼出し条件は", "caller restriction"),
        ("内部idやstep文脈", "internal step reference"),
        ("先行する内部run", "output origin"),
        ("内部stepの境界", "step structure"),
        ("動的・長大な", "input value"),
        ("inputs/steps", "unresolved input or step"),
        ("出力は内部stepの直接参照", "output form"),
        ("Composite内部if", "internal condition"),
        ("Compositeのwith", "arguments"),
        ("作業ディレクトリ", "working directory"),
        ("matrix", "matrix"),
    ]:
        if token in head:
            return reason
    return "other rejection"


def inspect(model, paths, specs):
    index = defaultdict(list)
    objects = {(o["job"], o["step"]) for o in model["objects"] if not o["cache"]}
    for j, job in enumerate(model["ir"]["jobs"]):
        for t, step in enumerate(job["steps"]):
            actual = re.sub(
                r"（caller [^）]*）(?=\.steps\[)", "", step["source"].removeprefix("./")
            )
            index[actual].append(
                ({op["kind"] for op in step["operations"]}, (j, t) in objects)
            )
    grades = []
    for op, addresses in paths:
        scores = []
        for address in addresses:
            scores.extend(
                [
                    1 if op not in got else 3 if obj or op == "Download" else 2
                    for got, obj in index[address]
                ]
                or [0]
            )
        grades.append((min(scores), max(scores)))
    notes = sum(
        t["code"] == "composite-workspace-snapshot" for t in model["ir"]["diagnostics"]
    )
    got = {
        re.sub(r"（caller [^）]*）(?=\.steps\[)", "", t["source"].removeprefix("./"))
        for t in model["ir"]["diagnostics"]
        if t["code"] == "composite-workspace-snapshot"
    }
    for name, spec in specs.items():
        if spec.get("assume_workspace_snapshot"):
            suffix = " -> " + name + "#" + spec["sha256"]
            for _, locations in paths:
                for location in locations:
                    prefix, sep, _ = location.partition(suffix + ".runs.steps[")
                    if sep:
                        check(prefix + suffix in got)
    return grades, notes


def attempt(d, binary, solver, flags, source_files, specs, content, paths):
    with TemporaryDirectory(dir=d) as tmp:
        cwd = Path(tmp)
        env = {
            "HOME": tmp,
            "TMPDIR": tmp,
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
        }
        args = [binary, *flags]
        files = source_files.copy()
        if specs:
            (cwd / "extra.json").write_text(json.dumps(specs, sort_keys=True))
            args.extend(["--composite-sources", "extra.json"])
            files.update({s["path"]: s["sha256"] for s in specs.values()})
        for name, h in files.items():
            path = cwd / name
            check(path.resolve().is_relative_to(cwd) and not path.exists())
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(content[h])
        compile_result = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
            check=False,
        )
        if compile_result.returncode == 1:
            return "rejected", classify(compile_result.stdout), [], 0
        if compile_result.returncode != 0:
            return "unknown", "abnormal compile", [], 0
        load = subprocess.run(
            [solver, "-int"],
            cwd=cwd,
            env=env,
            input=FLATTEN,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
            check=False,
        )
        if (
            load.returncode
            or b"NuSMV > FINISHED" not in load.stdout
            or b"Number of bits:" not in load.stdout
            or re.search(rb"ERROR|UNDEFINED|ABORTING", load.stdout, re.IGNORECASE)
        ):
            return "load failed", "hierarchy", [], 0
        grades, notes = inspect(read(cwd / "model.smv.map.json"), paths, specs)
        return "flat", "none", grades, notes


def secondary_features(g, get, refs):
    """Exploratory lexical tags of the entire route, not blame for the first error."""
    features = set()
    for spec in refs.values():
        doc = get(spec["sha256"])
        tags = definition(doc)
        features.update(
            tags
            & {
                "step tolerance",
                "working directory",
                "step reference in env",
                "step reference in run",
                "step reference in if",
                "step reference in with",
            }
        )
        for child in doc["runs"]["steps"]:
            if "continue-on-error" in child:
                flag = child["continue-on-error"]
                features.add(
                    "boolean text" if flag in ("true", "false") else "other tolerance"
                )
            for field in ("if", "run", "with", "env"):
                if re.search(
                    r"\binputs\s*(?:\.|\[)", str(child.get(field, "")), re.IGNORECASE
                ):
                    features.add("input in " + field)
    for call in g["edges"]:
        if call["kind"] == "action" and call["ref"] in refs:
            s, _ = step_at(get, g["nodes"], call)
            if "${{" in str(s.get("with", {})):
                features.add("call argument expression")
    return features


def collect(store, base, binary, solver, work):
    def guard():
        check(
            sha256(binary.read_bytes()).hexdigest() == COMPILER
            and sha256(solver.read_bytes()).hexdigest() == SOLVER
        )

    guard()
    work.mkdir(mode=0o700)
    counts = defaultdict(Counter)
    inventory = Counter()
    delta = Counter()
    features = defaultdict(Counter)
    for previous, g, w, trial, targets in cohort(store, base):
        kind = targets[0][2]
        inventory[kind + " roots"] += 1
        inventory[kind + " positions"] += len(targets)
        files, flags = workflow_files(w, previous)
        definitions = {}
        get = blobs(store, definitions)
        for n, h in files.items():
            definitions[h] = verified(store / "blobs" / h, h)
            check(verified(previous / "plain" / n, h) == definitions[h])
        old = read(previous / "composite/extra.json") if "composite" in trial else {}
        if old:
            check(catalogue(g, get, old.keys()) == old)
        wanted = set()
        paths = []
        try:
            for e, op, _ in targets:
                step_at(get, g["nodes"], e)
                routes_to_site = routes(g, e, wanted)
                paths.append((op, routes_to_site))
                inventory[kind + " chains"] += len(routes_to_site)
                for addr in routes_to_site:
                    inventory[kind + " depth " + str(addr.count(" -> "))] += 1
            supplement = catalogue(g, get, wanted)
            inventory["invalid local references"] += sum(
                ref.startswith("./") and not local(ref) for ref in wanted
            )
            inventory[kind + " identical augmented and route_only"] += (
                old | supplement == supplement
            )
        except Unavailable as exc:
            inventory["unavailable " + str(exc)] += len(targets)
            supplement = None
        options = [
            {},
            old,
            None if supplement is None else old | supplement,
            supplement,
        ]
        inventory[kind + " local references"] += sum(
            s.get("assume_workspace_snapshot", False)
            for s in (supplement or {}).values()
        )
        cache = {}
        statuses = []
        for arm, specs in zip(ARMS, options, strict=True):
            lane = counts[arm + " " + kind]
            lane["roots"] += 1
            lane["positions"] += len(targets)
            if specs is None:
                status, reason, grades, notes = "not tried", "unavailable", [], 0
            else:
                identity = json.dumps(specs, sort_keys=True)
                if identity not in cache:
                    try:
                        cache[identity] = attempt(
                            work,
                            binary,
                            solver,
                            flags,
                            files,
                            specs,
                            definitions,
                            paths,
                        )
                    except subprocess.TimeoutExpired:
                        cache[identity] = ("unknown", "timeout", [], 0)
                status, reason, grades, notes = cache[identity]
            statuses.append(status)
            lane[status + " roots"] += 1
            lane[status + " positions"] += len(targets)
            if reason != "none":
                lane["first " + reason] += 1
                lane["positions with first " + reason] += len(targets)
            if arm == "augmented" and supplement:
                features[kind + " " + reason].update(
                    secondary_features(g, get, supplement)
                )
            if status == "flat":
                if len(paths) != len(targets):
                    lane["uncertain positions"] += len(targets)
                    continue
                check(len(grades) == len(targets))
                lane["snapshot diagnostics"] += notes
                lane["roots all covered"] += all(a == 3 for a, _ in grades)
                for minimum, maximum in grades:
                    lane["all steps"] += minimum >= 1
                    lane["all operations"] += minimum >= 2
                    lane["all covered"] += minimum == 3
                    lane["some covered"] += minimum < 3 and maximum == 3
        inventory["compile attempts"] += len(cache)
        delta[kind + " previous " + statuses[1] + " to " + statuses[2]] += 1
    guard()
    check(not list(work.iterdir()))
    return {
        "inventory": inventory,
        "arms": counts,
        "previous_to_augmented": delta,
        "exploratory_features_by_root": features,
        "compiler": COMPILER,
        "solver": SOLVER,
    }


if __name__ == "__main__":
    try:
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        os.umask(0o077)
        result = collect(*(Path(v).resolve() for v in sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - suppress any source-dependent details
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        print("aggregate unavailable", trace.tb_lineno)
        raise SystemExit(1) from None
    print(json.dumps(result, indent=2, sort_keys=True))
