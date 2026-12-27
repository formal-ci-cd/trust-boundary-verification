"""Reconstruct a finite trace from the inert v564 recordings without reading the generated model."""

import re
import sys
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v564"), str(V / "v531")]
from inputs564 import TAGS, pair
from observe531 import encode, lines, need, read_file
from observe564 import collect


def logs(w, obs):
    need(encode(collect(w)) == encode(obs), "raw ID/permissions/marker checks")

    def time(s):
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")

    reverse = []
    for tag in TAGS:
        folder = w / "records" / tag
        prev = None
        for part in ["source", "reader"]:
            [job] = read_file(folder / (part + ".jobs.json"))["jobs"]
            run = read_file(folder / (part + ".json"))
            if prev is not None:
                need(prev <= time(run["created_at"]), "upstream completed")
            steps = job["steps"]
            if not steps:
                need(part == "reader" and run["conclusion"] == "skipped", "skip")
                if time(job["started_at"]) > time(job["completed_at"]):
                    reverse.append(tag)
                continue
            prev = time(job["completed_at"])
            stamps = [time(run["created_at"]), time(job["started_at"])]
            with ZipFile(folder / (part + ".zip")) as z:
                for i, step in enumerate(steps, 1):
                    need(step["number"] == i, "step ordinal")
                    stamps.extend(
                        [time(step["started_at"]), time(step["completed_at"])]
                    )
                    text = lines(z, job["name"], step)
                    if step["name"] == "Replace":
                        need(
                            0
                            < text.index(") deleted")
                            < text.index("successfully finalized."),
                            "deletion before creation",
                        )
                    if (
                        step["name"].startswith("Receive ")
                        and step["conclusion"] == "success"
                    ):
                        need(
                            0
                            < text.index("Expected Digest:")
                            < text.index("digest of downloaded artifact")
                            < text.index("Artifact download completed successfully."),
                            "download",
                        )
            stamps.extend([prev, time(run["updated_at"])])
            need(stamps == sorted(stamps), "job chronology")
    need(sorted(reverse) == ["guard", "same", "stop"], "skipped pseudotimes")


def sites(tag):
    source = pair(tag)
    # The fixed pair has two serial jobs. Slot numbering follows the order of the written sites.
    labels = [
        re.findall(r"^      - name: (.+)$", source[name].decode(), re.MULTILINE)
        for name in ("source.yml", "reader.yml")
    ]
    stores = {
        i: title
        for i, title in enumerate(labels[0])
        if not title.startswith("Prepare ")
    }
    names = {
        "Store": "note",
        "Replace": "note",
        "Missing": "missing",
        "Omitted": "skipped",
        "Post failure": "post",
        "No input": "note",
    }
    put = {i: names[t] for i, t in stores.items()}
    take = {
        i: t.split()[1] for i, t in enumerate(labels[1]) if t.startswith("Receive ")
    }
    routes = [
        (src, dst)
        for dst, name in take.items()
        for src, art in put.items()
        if art == name
    ]
    return labels, stores, put, take, routes


def chain(tag, case):
    labels, stores, put, take, routes = sites(tag)
    jobs = [case["jobs"][j] for j in ["send", "collect"]]
    created = set(case["remaining"] + case["deleted"])
    live = set()
    received = set()
    state = {"fork_r0": True, "pr_placement_context": True}
    for j, n in enumerate(labels):
        state[f"pc_j{j}"] = "waiting"
        state[f"had_failure_j{j}"] = False
        for k in range(len(n)):
            for kind in ["outcome", "conclusion"]:
                state[f"{kind}_j{j}_s{k}"] = "pending"
    for i, t in stores.items():
        if t in ("Replace", "No input"):
            state[f"artifact_pending_j0_s{i}"] = False
    states = []

    def append(event):
        for k, i in enumerate(put):
            state[f"object_{k}"] = f"send@{i}" in live
        for k, (i, j) in enumerate(routes):
            key = f"object_receipt_{k}"
            state[key] = state[key + "_untrusted"] = state[key + "_pr_restored"] = (
                i,
                j,
            ) in received
        state["pr_object_available"] = bool(live)
        state["pr_object_restored"] = bool(received)
        state["pr_object_restored_contents_write"] = (
            bool(received) and jobs[1]["contents"] == "write"
        )
        state["pr_artifact_boundary"] = (
            state["pr_object_restored_contents_write"] and jobs[0]["contents"] == "read"
        )
        states.append((event, state.copy()))

    append("initial")
    for j, job in enumerate(jobs):
        pc = f"pc_j{j}"
        if job["status"] == "skipped":
            need(j == 1 and job["steps"] == [], "skipped job without step records")
            state[pc] = "skipped"
            append("collect skipped")
            continue
        need([s["label"] for s in job["steps"]] == labels[j], "exact sequence")
        state[pc] = "s0"
        append("collect start" if j else "send start")
        for i, step in enumerate(job["steps"]):
            title = step["label"]
            outcome = step["conclusion"]
            if title == "Replace":
                [previous] = case["deleted"]
                live.remove(previous)
                state[f"artifact_pending_j0_s{i}"] = True
                append("delete previous")
                state[f"artifact_pending_j0_s{i}"] = False
            if j == 0 and f"send@{i}" in created:
                need(i in put and outcome == "success", "successful creation")
                live.add(f"send@{i}")
            if j == 1 and i in take and outcome == "success":
                selected = case["downloads"][take[i]]
                need(selected in live, "live generation")
                edge = (int(selected.split("@")[1]), i)
                need(edge in routes, "receipt binding")
                received.add(edge)
            if outcome == "failure":
                state[f"had_failure_j{j}"] = True
            state[f"outcome_j{j}_s{i}"] = state[f"conclusion_j{j}_s{i}"] = outcome
            state[pc] = (
                f"s{i + 1}"
                if i + 1 < len(labels[j])
                else {"success": "done", "failure": "failed"}[job["status"]]
            )
            append(title + " " + outcome)
    need(
        live == set(case["remaining"]) and len(received) == len(case["downloads"]),
        "final inventory",
    )
    need(len({encode(s) for _, s in states}) == len(states), "injective trace")
    return states
