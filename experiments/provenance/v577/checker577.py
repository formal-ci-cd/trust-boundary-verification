"""Translation validation. Construct the source graph before invoking the compiler."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from frontend577 import decode, need, unique

D = Path(__file__).resolve().parent
V = D.parent
L = V / "v576"
sys.path[:0] = [str(V / "v554"), str(L)]
from check554 import verify
from proofs576 import build_proofs


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(x):
    return hashlib.sha256(x).hexdigest()


def atom(x):
    return "v" + x.encode().hex()


@contextmanager
def bridge(command, env=None):
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env
    ) as proc:

        def send(data):
            proc.stdin.write(encode(data))
            proc.stdin.flush()
            response = proc.stdout.readline()
            need(response, "reference interpreter exited")
            return json.loads(response, object_pairs_hook=unique)

        try:
            yield send
        finally:
            proc.stdin.close()
            proc.wait(timeout=15)
    need(proc.returncode == 0, "interpreter failure")


@contextmanager
def interpreters(lean, work):
    build = work / "lean"
    proof = build_proofs(lean, build)
    need(proof == json.loads((L / "proofs.json").read_bytes()), "theorem dependencies")
    env = {**os.environ, "LEAN_PATH": str(build)}
    with (
        bridge(["ruby", D / "yaml577.rb"]) as yaml,
        bridge([lean, "--run", L / "Graph.lean"], env) as graph,
    ):
        yield yaml, graph


def locations(cfg, kind):
    return [
        (j, k, op)
        for j, code in enumerate(cfg["jobs"])
        for k, op in enumerate(code)
        if op["kind"] == kind
    ]


def routes(cfg):
    return [
        (a, b)
        for b in locations(cfg, "fetch")
        for a in locations(cfg, "save")
        if a[2]["name"] == b[2]["name"]
    ]


def fingerprint(cfg, bits, state, violation):
    core, log = state
    live = {o["site"]: o for o in core["live"]}
    need(
        len(live) == len(core["live"]) == len({o["name"] for o in core["live"]}),
        "inventory collision",
    )
    fork = cfg["externalPR"]
    terms = {"fork_r0": fork, "pr_placement_context": fork}
    reader = len(cfg["jobs"]) - 1
    for ref, val, ok in bits:
        terms[
            f"unknown_j{reader}_"
            + atom(f'Equal(Reference("{ref}"), Text("{val}"), true)')
        ] = ok
    for j, (job, code) in enumerate(zip(core["jobs"], cfg["jobs"], strict=True)):
        outcomes = job["outcomes"]
        phase = job["phase"]
        terms[f"pc_j{j}"] = (
            f"s{len(outcomes)}" if phase in ("running", "creating") else phase
        )
        terms[f"had_failure_j{j}"] = "failure" in outcomes
        for k, op in enumerate(code):
            suffix = f"_j{j}_s{k}"
            result = outcomes[k] if k < len(outcomes) else "pending"
            terms["outcome" + suffix] = atom(
                "failure" if result == "tolerated" else result
            )
            terms["conclusion" + suffix] = atom(
                "success" if result == "tolerated" else result
            )
            if op["replace"]:
                terms["artifact_pending" + suffix] = phase == "creating" and k == len(
                    outcomes
                )
        paths = {o["path"] for o in code if o["kind"] in ("write", "read", "save")}
        for path in sorted(paths):
            key = f"file_j{j}_" + atom("/workspace/" + path)
            val = dict(job["files"]).get(path)
            terms[key] = val is not None
            terms[key + "_untrusted"] = val is not None
            terms[key + "_shared"] = j == reader and val is not None
            if j == reader:
                terms[key + "_content"] = atom(val or "")
    for _, _, op in locations(cfg, "save"):
        i = op["site"]
        key = f"object_{i}"
        terms[key] = i in live
        # A deleted slot has no observable payload, even if an implementation retains stale bits.
        terms[f"({key} & {key}_untrusted)"] = i in live
    pairs = []
    for idx, ((_, _, put), (_, _, get)) in enumerate(routes(cfg)):
        pair = [put["site"], get["site"]]
        pairs.append(pair)
        k = f"object_receipt_{idx}"
        terms[k] = terms[k + "_untrusted"] = pair in log
        terms[k + "_pr_restored"] = pair in log and fork
    need(all(p in pairs for p in log), "receipt identity")
    terms["pr_object_available"] = fork and any(r[0] in live for r in pairs)
    terms["pr_object_restored"] = fork and bool(log)
    terms["pr_object_restored_contents_write"] = (
        fork and bool(log) and cfg["receiverWrite"]
    )
    terms["pr_artifact_boundary"] = violation
    need(
        violation
        is (
            terms["pr_object_restored_contents_write"]
            and any(not cfg["senderWrite"][p[0]] for p in log)
        ),
        "monitor",
    )
    return terms


def project(cases):
    labels, edges, roots = [], [], []
    for cfg, bits, g in cases:
        root = len(labels)
        roots.append(root)
        for s, b, dest in zip(g["states"], g["boundary"], g["edges"], strict=True):
            labels.append(fingerprint(cfg, bits, s, b))
            need(
                dest and all(0 <= i < len(g["states"]) for i in dest), "reference edges"
            )
            edges.append([root + t for t in dest])
    reached = set(roots)
    queue = list(roots)
    for i in queue:
        for t in edges[i]:
            if t not in reached:
                queue.append(t)
                reached.add(t)
    need(
        len(reached) == len(labels) and all(i in row for i, row in enumerate(edges)),
        "closure",
    )
    need(
        len({tuple(q) for q in labels}) == 1
        and len({encode(q) for q in labels}) == len(labels),
        "indistinguishable positions",
    )
    return labels, edges, roots


def conditions(labels, edges, roots):
    def term(k, v):
        return (k if v else "!" + k) if type(v) is bool else f"{k} = {v}"

    defs = {
        f"ref{i}": " & ".join(term(k, v) for k, v in label.items())
        for i, label in enumerate(labels)
    }
    defs["covered"] = " | ".join(defs)
    defs["initial_positions"] = " | ".join(f"ref{i}" for i in roots)
    expect = {
        "FALSE": False,
        "initial_positions": True,
        "AG covered": True,
        "AG !pr_artifact_boundary": not any(x["pr_artifact_boundary"] for x in labels),
    }
    for i in roots:
        expect[f"!ref{i}"] = False
    for i, row in enumerate(edges):
        defs[f"dest{i}"] = " | ".join(f"ref{j}" for j in row)
        expect[f"!(EF ref{i})"] = False
        expect[f"AG (ref{i} -> AX dest{i})"] = True
        for j in row:
            expect[f"AG (ref{i} -> EX ref{j})"] = True
    source = "DEFINE\n" + "".join(f"  {k} := {v};\n" for k, v in defs.items())
    source += "".join(f"CTLSPEC NAME tv_{j} := {q};\n" for j, q in enumerate(expect))
    return source.encode(), expect


def prepare(files, interp):
    parse, graph = interp
    pair = parse([files[k].decode() for k in ("source.yml", "reader.yml")])
    cfgs = decode(pair, files["settings.json"])
    need(routes(cfgs[0][0]), "no route")
    cases = [(cfg, bits, graph(cfg)) for cfg, bits in cfgs]
    return cases, project(cases)


def bind(cfg, raw, meta):
    need(
        raw.splitlines().count(
            b"CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;"
        )
        == 1,
        "main property",
    )
    need(
        [(o["id"], o["job"], o["step"]) for o in meta["objects"]]
        == [(f"object_{a['site']}", j, k) for j, k, a in locations(cfg, "save")],
        "site binding",
    )
    need(
        [
            (o["object"], o["received"], o["job"], o["step"])
            for o in meta["object_receipts"]
        ]
        == [
            (f"object_{a['site']}", f"object_receipt_{i}", j, k)
            for i, ((_, _, a), (j, k, _)) in enumerate(routes(cfg))
        ],
        "route binding",
    )


def compile_pair(binary, path, files):
    path.mkdir()
    for k, v in files.items():
        (path / k).write_bytes(v)
    with (path / "compile.log").open("xb") as log:
        subprocess.run(
            [
                binary,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ],
            cwd=path,
            check=True,
            stdout=log,
            stderr=log,
            timeout=60,
        )
    return (path / "pair.smv").read_bytes(), json.loads(
        (path / "pair.smv.map.json").read_bytes(), object_pairs_hook=unique
    )


def check(binary, path, files, interp):
    cases, projection = prepare(files, interp)
    (labels, edges, roots) = projection
    extra, expected = conditions(*projection)
    raw, meta = compile_pair(binary, path, files)
    bind(cases[0][0], raw, meta)
    (path / "ref.json").write_bytes(encode(cases))
    probe, actual = verify(
        Path(shutil.which("NuSMV")).resolve(), path, raw, extra, "audit"
    )
    need(actual.keys() == expected.keys(), "incomplete answer set")
    diff = [q for q, v in expected.items() if actual[q] is not v]
    return {
        "inputs": {k: sha(v) for k, v in files.items()},
        "source_graph": sha(encode(cases)),
        "model": sha(raw),
        "probe": probe,
        "questions": len(expected),
        "answers": sha(encode(actual)),
        "states": len(labels),
        "edges": sum(map(len, edges)),
        "initial": len(roots),
        "atoms": len(labels[0]),
        "diagnostics": sorted({x["code"] for x in meta["ir"]["diagnostics"]}),
        "B": not actual["AG !pr_artifact_boundary"] if not diff else None,
        "different": diff,
    }
