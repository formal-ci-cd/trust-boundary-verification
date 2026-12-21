"""Comparators restricted to the frozen v156 grammar. Not a project scanner."""

import json
import sys
from collections import Counter, defaultdict, deque
from functools import lru_cache
from pathlib import Path

import yaml
from check import PIN, STAGES
from fixtures156 import bits, cases, digest, dump, need

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v119"), str(V / "v155")]
from reference155 import target_ids


@lru_cache(None)
def parse(body):
    return yaml.load(body, Loader=yaml.BaseLoader)


def connected(edges):
    visited = set()
    todo = deque(["origin"])
    while todo:
        n = todo.popleft()
        if n == "destination":
            return True
        if n not in visited:
            visited.add(n)
            todo.extend(edges.get(n, []))
    return False


def enabled(step):
    return {"true": True, "false": False}[step.get("if", "true")]


def graph(send, receive, guards):
    edges = defaultdict(list)
    for i, s in enumerate(send):
        if "uses" in s and (not guards or enabled(s)):
            edges["origin"].append(i)
            edges[i].append(s["with"]["name"])
    if not guards or enabled(receive):
        edges[receive["with"]["name"]].append("destination")
    return connected(edges)


def sequence(send, consumer):
    # Exact only in this finite grammar; no cancellation, opaque commands or concurrency.
    workspace = set()
    archives = {}
    success = True
    for step in send:
        if not enabled(step):
            continue
        if "uses" in step:
            args = step["with"]
            if args["path"] in workspace:
                archives[args["name"]] = workspace.copy()
        elif step["run"] == "echo card > note.txt":
            workspace.add("note.txt")
        elif step["run"] == "rm -f note.txt":
            workspace.discard("note.txt")
        elif step["run"] == "exit 1":
            success = False
            break
        else:
            raise ValueError("outside fixture")
    [step] = consumer["steps"]
    target = step["with"]["name"]
    ok = {"true": True, "github.event.workflow_run.conclusion == 'success'": success}[
        consumer["if"]
    ]
    return (
        bool(archives),
        target in archives,
        ok and enabled(step) and target in archives,
    )


def decide(policy, stages):
    if policy is None:
        return "unspecified"
    if policy == "permit":
        return "permitted"
    index = {"deny-restore": 2, "deny-write-receiver": 3}[policy]
    if stages is None or "?" in stages:
        return "unknown"
    need(stages in {"0000", "1000", "1100", "1110", "1111"}, "order")
    return "violation" if stages[index] == "1" else "not-reached"


def confusion(rows):
    c = Counter()
    for truth, guess in rows:
        c[("T" if truth == guess else "F") + ("P" if guess else "N")] += 1
    return {n: c[n] for n in ("TP", "TN", "FP", "FN")}


def answer(row):
    return bits(*(row["answers"][name] for name in STAGES))


def score(d):
    labels = json.loads((d / "plan.json").read_text())
    need(digest((d / "plan.json").read_bytes()) == PIN, "frozen cases")
    byrun = {}
    for run in ("first", "after"):
        rec = json.loads((d / run / "run.json").read_text())
        p = d / run / "rows.json"
        need(
            rec["labels"] == PIN and digest(p.read_bytes()) == rec["rows"],
            "trial digest",
        )
        byrun[run] = json.loads(p.read_bytes())
        need(byrun[run].keys() == labels.keys(), "cohort")
    comparisons = defaultdict(list)
    rights = defaultdict(list)
    checks = Counter()
    policies = defaultdict(Counter)
    cache = defaultdict(Counter)
    examples = {}
    for key, files, expect in cases():
        path = d / "after" / key
        row = byrun["after"][key]
        prior = byrun["first"][key]
        for run in byrun:
            trial = d / run / key
            need(all((trial / n).read_bytes() == v for n, v in files.items()), "inputs")
            need(digest((trial / "pair.smv").read_bytes()) == row["smv"], "model")
        need(
            all(row[n] == prior[n] for n in ("smv", "answers", "diagnostics")),
            "regression",
        )
        need(
            (path / "pair.smv.map.json").read_bytes()
            == (d / "first" / key / "pair.smv.map.json").read_bytes(),
            "map",
        )
        a = row["answers"]
        need(a["seen"] == expect["transfer"], "transfer")
        if key.startswith("C"):
            need(a["created"] == expect["save"], "cache save")
            c = cache[["push", "pull_request", "pull_request_target"][int(key[1])]]
            c["n"] += 1
            c["saved"] += a["created"]
            c["restored"] += a["seen"]
            continue
        stages = answer(row)
        need(stages == expect["stages"] == row["fast"] == prior["fast"], "stages")
        need(a["all_saved"] == expect["any_saved"], "all saved")
        for n in [
            "mix",
            "target_without_broad",
            "wrong_source",
            "wrong_origin",
            "write_without_transfer",
        ]:
            need(not a[n], n)
        need(
            target_ids(files["source.yml"], files["reader.yml"]) == {1}, "target index"
        )
        sender = parse(files["source.yml"])["jobs"]["send"]["steps"]
        receiver = parse(files["reader.yml"])["jobs"]["receive"]
        [step] = receiver["steps"]
        fork = json.loads(files["settings.json"])["runs"][0]["fork"]
        write = receiver["permissions"]["contents"] == "write"
        broad, target, arrived = sequence(sender, receiver)
        need(
            (fork and broad) == a["all_saved"] and (fork and target) == a[STAGES[1]],
            "independent save",
        )
        checks["broad"] += fork and broad
        checks["target"] += fork and target
        checks["different_answers"] += fork and broad != target
        checks["different_in_a_state"] += a["different_saves"]
        methods = {
            "syntax": fork and any("uses" in s for s in sender) and "uses" in step,
            "graph": fork and graph(sender, step, False),
            "guarded": fork and graph(sender, step, True),
            "sequence": fork and arrived,
            "model": stages[2] == "1",
        }
        for name, value in methods.items():
            comparisons[name].append((expect["stages"][2] == "1", value))
            rights[name].append((expect["stages"][3] == "1", value and write))
        for pol in [None, "permit", "deny-restore", "deny-write-receiver"]:
            policies[pol or "unset"][decide(pol, stages)] += 1
        for tag, cond in [
            ("unrelated", broad and not target and fork),
            ("hidden_delete", methods["guarded"] and not target),
            ("after_failure", methods["guarded"] and target and not arrived),
        ]:
            if cond:
                examples.setdefault(tag, key)
    return {
        "input_pin": PIN,
        "baseline": byrun["first"].keys() == byrun["after"].keys(),
        "stored": checks,
        "invariants_per_case": 5,
        "unit_examples": examples,
        "cache": cache,
        "P2": {n: confusion(v) for n, v in comparisons.items()},
        "P2w": {n: confusion(v) for n, v in rights.items()},
        "policies": policies,
    }


if __name__ == "__main__":
    r = score(Path(sys.argv[1]))
    print(json.dumps(r, ensure_ascii=False))
    if len(sys.argv) == 3:
        dump(Path(sys.argv[2]), r)
    else:
        need(
            json.loads((Path(__file__).parent / "results.json").read_text()) == r,
            "published",
        )
