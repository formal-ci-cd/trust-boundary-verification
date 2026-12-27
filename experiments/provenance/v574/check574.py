"""Necessary conditions from the twelve fixed single-sender/single-receiver definitions only."""

import copy
import json
import subprocess
import sys
from fractions import Fraction
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v564"))
from inputs564 import TAGS, digest, encode, gated, need, pair, register
from observe531 import read_file

UP = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
DOWN = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"
SAME = "github.event.workflow_run.head_repository.full_name == github.repository"
CONCLUSION = "github.event.workflow_run.conclusion == "
LEVELS = ["receiver", "clean_workspace", "normal_service"]


def independent(s, r):
    # This is a proof by exclusion over these hash-bound controls, not a YAML interpreter.
    need(
        s["on"] == "pull_request"
        and r["on"]
        == {"workflow_run": {"workflows": [s["name"]], "types": ["completed"]}},
        "trigger",
    )
    need(list(s["jobs"]) == ["send"] and list(r["jobs"]) == ["collect"], "single route")
    send = s["jobs"]["send"]["steps"]
    collect = r["jobs"]["collect"]
    guard = collect["if"].split(" && ")
    downloads = [x for x in collect["steps"] if "uses" in x]
    need(
        downloads
        and all(
            x["uses"] == DOWN
            and x["with"]["run-id"] == "${{ github.event.workflow_run.id }}"
            for x in downloads
        ),
        "origin",
    )
    need(
        all(
            x.get("run")
            in (None, "echo NOTE-S", "cat note/note.txt", "cat post/note.txt")
            for x in collect["steps"]
        ),
        "other reader",
    )
    if collect["permissions"]["contents"] == "read":
        return 1, "no_write"
    if all(x.get("if") is False for x in downloads):
        return 1, "never_download"
    if SAME in guard:
        return 1, "fork_is_distinct"
    # Empty workspace, no previous attempt or other source of files. Only note.txt is created.
    uploads = [x for x in send if "uses" in x]
    need(uploads and all(x["uses"] == UP for x in uploads), "other sender")
    need(
        all(
            x.get("run") in (None, "echo NOTE-A > note.txt", "echo NOTE-B > note.txt")
            for x in send
        ),
        "writers",
    )
    need(
        all(
            x["with"]["path"] in {"note.txt", "absent.txt", "missing.txt"}
            for x in uploads
        ),
        "paths",
    )
    if all(x["with"]["path"] != "note.txt" for x in uploads):
        return 2, "nothing_to_store"
    if CONCLUSION + "'success'" in guard and any(
        x["with"]["path"] != "note.txt"
        and x["with"].get("if-no-files-found") == "error"
        and "if" not in x
        and "continue-on-error" not in x
        for x in uploads
    ):
        return 2, "mandatory_error"
    # Stronger premise: both the write and this sole upload complete normally,
    # including the end of the job. Do not infer this merely from the last run.
    if (
        CONCLUSION + "'failure'" in guard
        and len(send) == 2
        and send[0].get("run") == "echo NOTE-A > note.txt"
        and send[1].get("uses") == UP
        and send[1]["with"]["path"] == "note.txt"
    ):
        return 3, "normal_success"
    return 0, None


def cases(live):
    head, slug = "a" * 40, "sample-owner/text"
    if live:
        p = read_file(live / "records/pr.json")
        head, slug = p["head"]["sha"], p["head"]["repo"]["full_name"]
        need(slug.lower() != p["base"]["repo"]["full_name"].lower(), "distinct")
    need(register() == read_file(V / "v564/inputs.json"), "fixed inputs")
    batch = []
    for t in TAGS:
        files = pair(t)
        files["reader.yml"] = gated(files["reader.yml"], head, slug)
        if live:
            need(
                {k: digest(x) for k, x in files.items()}
                == read_file(V / "v564/observed.json")["rows"][t]["hosted"],
                "hosted",
            )
        batch.append([files[k].decode() for k in ("source.yml", "reader.yml")])
    parsed = json.loads(
        subprocess.check_output(["ruby", D / "source574.rb"], input=encode(batch))
    )
    return dict(zip(TAGS, parsed, strict=True))


def control(src, reader, reason):
    s, r = copy.deepcopy((src, reader))
    job = r["jobs"]["collect"]
    if reason == "no_write":
        job["permissions"]["contents"] = "write"
    elif reason == "never_download":
        job["steps"][0].pop("if")
    elif reason == "fork_is_distinct":
        job["if"] = job["if"].replace(SAME, SAME.replace(" == ", " != "))
    elif reason == "nothing_to_store":
        s["jobs"]["send"]["steps"][1]["with"]["path"] = "note.txt"
    elif reason == "mandatory_error":
        s["jobs"]["send"]["steps"][2]["with"]["if-no-files-found"] = "warn"
    elif reason == "normal_success":
        job["if"] = job["if"].replace("'failure'", "'success'")
    else:
        raise ValueError(reason)
    need(independent(s, r) == (0, None), "stale certificate")


def score(live=None):
    batch = cases(live)
    facts = {t: independent(*p) for t, p in batch.items()}
    for t, (_, reason) in facts.items():
        if reason:
            control(*batch[t], reason)
    # Only now read the predictions and witness labels.
    data = read_file(V / "v571/score.json")
    y = data["lab_observed_B"]
    p = data["lab"]["after_event"]["may"]
    need(
        set(y) == set(p) == set(TAGS)
        and all(type(i) is bool for i in [*p.values(), *y.values()]),
        "cohort",
    )
    need(
        all(not y[t] or not facts[t][0] for t in TAGS), "witness contradicts exclusion"
    )
    rows = {}
    for k, level in enumerate(LEVELS, 1):
        neg = {t: z for t, (i, z) in facts.items() if 0 < i <= k}
        unknown = sorted(t for t in TAGS if not y[t] and t not in neg)
        known = [t for t in TAGS if t not in unknown]

        def count(label, pred, known=known):
            return sum(y[t] is label and p[t] is pred for t in known)

        tp, fp, tn, fn = (
            count(i, j)
            for i, j in ((True, True), (False, True), (False, False), (True, False))
        )
        need(
            tp + fp + tn + fn + len(unknown) == len(TAGS) and tp > 0,
            "partition and nonzero denominators",
        )
        completions = []
        for assignment in product((False, True), repeat=len(unknown)):
            truth = y | dict(zip(unknown, assignment, strict=True))
            hits = sum(p[t] and truth[t] for t in TAGS)
            completions.append(
                (
                    sum(truth.values()) - hits,
                    Fraction(hits, sum(truth.values())),
                    Fraction(hits, sum(p.values())),
                )
            )
        misses, recall, precision = zip(*completions, strict=True)
        rows[level] = {
            "tp_confirmed": tp,
            "fp_confirmed": fp,
            "tn_confirmed": tn,
            "fn_confirmed": fn,
            "excluded": neg,
            "unknown": unknown,
            "assignments": len(completions),
            "fn_range": [min(misses), max(misses)],
            "recall_range": [str(min(recall)), str(max(recall))],
            "precision_range": [str(min(precision)), str(max(precision))],
        }
    need(
        [len(z["excluded"]) for z in rows.values()] == [3, 5, 6]
        and len(set(rows[LEVELS[-1]]["excluded"].values())) == 6,
        "reasons",
    )
    return rows


if __name__ == "__main__":
    result = score()
    if sys.argv[1:] == ["--print"]:
        sys.stdout.buffer.write(encode(result))
    else:
        if len(sys.argv) == 2:
            need(result == score(Path(sys.argv[1])), "transfer")
        need(
            len(sys.argv) <= 2 and encode(result) == (D / "results.json").read_bytes(),
            "results",
        )
        print("v574: independently excluded 3/5/6 cases; 6 controls")
