"""Preregistered synthetic inputs and full event histories. Never invokes a workflow or solver."""

import hashlib
import json
from collections import defaultdict
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
BASE = (D.parents[2] / "examples/receipt-dependencies/settings.json").read_bytes()
FORMS = ("NZp", "NN", "NR", "NNR", "NNA", "NRN", "NRRp", "NRA")
GUARDS = {
    "S": "github.event.workflow_run.conclusion == 'success'",
    "F": "github.event.workflow_run.conclusion == 'failure'",
    "A": "always()",
    "Z": "false",
}
RIGHTS = {"r": "read", "w": "write"}
PILOT = {
    f"{form}-{controls}"
    for i, form in enumerate(FORMS)
    for controls in (
        "000-SF-rw-0",
        "111-AA-wr-u",
        (
            "101-ZZ-ww-1", "010-AF-wr-0", "001-SF-rw-0", "100-SA-rr-u",
            "001-SZ-rw-0", "110-SF-wr-0", "100-AA-rw-0", "010-SF-rw-0",
        )[i],
    )
}


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def settings():
    return product(FORMS, "01", "01", "01", ("SF", "SA", "AF", "AA", "SZ", "ZZ"),
                   ("rr", "rw", "wr", "ww"), "01u")


def key(form, allow, delete, fixed, guards, rights, token):
    return f"{form}-{allow}{delete}{fixed}-{guards}-{rights}-{token}"


def inputs(form, allow, delete, fixed, guards, rights, token):
    uploads = form.removesuffix("p")
    source = """name: Notes
on: pull_request
permissions: {contents: write}
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - run: |
"""
    for i in range(len(uploads)):
        source += f"          echo sample{i} > item{i}.txt\n"
    for i, step in enumerate(uploads):
        source += "      - uses: actions/upload-artifact@v4\n"
        if step in "AZ":
            source += f"        if: {GUARDS[step]}\n"
        if i:
            source += f"        continue-on-error: {json.dumps(allow == '1')}\n"
        source += f"        with:\n          name: report\n          path: item{i}.txt\n"
        if step in "RA":
            source += "          overwrite: true\n"
    if form.endswith("p"):
        source += "      - run: echo done > finish.txt\n"
    reader = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
"""
    for i, (guard, right) in enumerate(zip(guards, rights, strict=True)):
        reader += f"""  receive{i}:
    runs-on: ubuntu-latest
    if: {GUARDS[guard]}
    permissions: {{actions: read, contents: {RIGHTS[right]}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: report
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    cfg = json.loads(BASE)
    cfg.update(classify_receipts=True, split_artifact_overwrite=True,
               assume_overwrite_delete=delete == "1")
    if fixed == "0":
        del cfg["operation_outcome"]
    if token == "u":
        del cfg["send_write_tokens"]
    else:
        cfg["send_write_tokens"] = token == "1"
    return {"source.yml": source.encode(), "reader.yml": reader.encode(),
            "settings.json": encode(cfg)}


def sender(form, allow, delete, fixed):
    # An unsuccessful preparation cannot produce a nonempty report.
    if fixed == "0":
        yield ("no-files",), None, "F"

    def walk(events, live, status):
        i = len(events)
        if i == len(form):
            yield events, live, status
            return
        step = form[i]
        if step == "Z" or (status == "F" and step != "A"):
            yield from walk(events + ("skip",), live, status)
            return
        if step == "p":
            yield events + ("done",), live, "S"
            if fixed == "0":
                yield events + ("post-fail",), live, "F"
            return
        failure = status if i and allow == "1" else "F"
        if live is not None:
            if step == "N":
                yield from walk(events + ("conflict",), live, failure)
                return
            if delete == "0":
                yield from walk(events + ("keep",), live, failure)
        # Successful deletion is not undone if the following creation fails.
        if fixed == "0":
            yield from walk(events + ("empty",), None, failure)
        yield from walk(events + ("save",), i, status)

    yield from walk((), None, "S")


def histories(form, allow, delete, fixed, guards, rights, token):
    for events, live, status in sender(form, allow, delete, fixed):
        jobs = []
        for guard, right in zip(guards, rights, strict=True):
            if live is None or guard not in ("A", status):
                jobs.append(("-",))
            elif fixed == "1":
                jobs.append((right,))
            else:
                jobs.append((right, "-"))
        for permission, left, right in product("01" if token == "u" else token, *jobs):
            yield permission, events, live, left + right


def predict(*args):
    entries = {
        (i, phase): defaultdict(set)
        for i in range(len(args[0].removesuffix("p")))
        for phase in ("saved", "sent")
    }
    restored = write = gain = False
    for token, events, live, receipts in histories(*args):
        restored |= receipts != "--"
        write |= "w" in receipts
        elevated = "w" in receipts and token == "0"
        gain |= elevated
        for i, event in enumerate(events):
            if event != "save":
                continue
            outcome = "M" if live != i or receipts == "--" else "G" if elevated else "P"
            entries[i, "saved"][token, events[: i + 1]].add(outcome)
            if live == i:
                entries[i, "sent"][token, events].add(outcome)
    answer = {
        "no_pr_object_restored": restored,
        "no_pr_object_restored_contents_write": write,
        "no_pr_artifact_boundary": gain,
    }
    for (i, phase), groups in entries.items():
        prefix = f"no_delivery_object_{i}_{phase}"
        answer[prefix] = bool(groups)
        initial = defaultdict(set)
        for (token, _), ends in groups.items():
            initial[token].update(ends)
        answer[prefix + "_same_initial"] = any({"G", "P"} <= s for s in initial.values())
        answer[prefix + "_entry_stuck"] = any(not s for s in groups.values())
        for label, targets in (
            ("gain", "G"), ("plain", "P"), ("missing", "M"),
            ("both_received", "GP"), ("gain_missing", "GM"),
            ("plain_missing", "PM"), ("three", "GPM"),
        ):
            answer[prefix + "_entry_" + label] = any(
                set(targets) <= s for s in groups.values()
            )
    return answer


def cases():
    for args in settings():
        yield key(*args), inputs(*args), predict(*args)


def snapshot():
    return {
        k: [{n: sha(blob) for n, blob in y.items()}, sha(encode(w)), k in PILOT]
        for k, y, w in cases()
    }


if __name__ == "__main__":
    print(encode(snapshot()).decode(), end="")
