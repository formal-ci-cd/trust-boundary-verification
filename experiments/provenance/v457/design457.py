"""Predict exact sample outcomes from the unchanged, fixed v408 inputs."""

import hashlib
import json
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v408"))
from primary408 import selected

LABELS = ("empty", "G", "P", "GP", "M", "GM", "PM", "GPM")
PHASES = ("saved", "sent")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def need(ok, context):
    if not ok:
        raise ValueError(context)


def inspect(k, y):
    # Deliberately accept only the literal series, including every report body.
    count, topology, kind, permission = k.split("-")
    n = int(count)
    need(n in (10, 22, 31, 40, 48) and topology in ("wide", "chain")
         and kind in ("K", "R") and permission in ("read", "write"), k)
    cfg = json.loads(y["settings.json"])
    need(cfg["operation_outcome"] is True and cfg["disable_cancel_input"] is True
         and cfg["require_artifact_selection"] is True and cfg["send_write_tokens"] is False
         and cfg["repository_visibility"] == "public" and cfg["runs"][0]["fork"] is True
         and [r["event"] for r in cfg["runs"]] == ["pull_request", "workflow_run"]
         and cfg["runs"][1]["workflow_present"] is True
         and cfg["trace_run_pair"] == [0, 1] and cfg["trace_write_scopes"] == ["contents"]
         and cfg["trace_pr_placement"] == "boundary"
         and not ({"assume_overwrite_delete", "split_artifact_overwrite"} & cfg.keys()), k)
    source = """name: ParcelSeries
on: pull_request
permissions: {contents: read}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
"""
    for i in range(4):
        source += f"      - run: echo value{i} > sample{i}.txt\n"
    for i in range(4):
        source += f"""      - if: {"always()" if i == 2 else "true"}
        uses: actions/upload-artifact@v4
        continue-on-error: {str(i == 3 and kind == 'K').lower()}
        with:
          name: sample
          path: sample{i}.txt
          overwrite: {str(i > 0).lower()}
"""
    for j in range(1, n):
        source += f"  report{j}:\n"
        if topology == "chain" and j > 1:
            source += f"    needs: report{j - 1}\n"
        source += f"""    runs-on: ubuntu-latest
    steps:
      - run: echo note > report.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report-{j}
          path: report.txt
"""
    reader = """name: ReadSeries
on:
  workflow_run:
    workflows: [ParcelSeries]
    types: [completed]
jobs:
  inspect:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == 'failure'
    permissions: {actions: read, contents: PERMISSION}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: sample
          path: inbox
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}
"""
    need(source.encode() == y["source.yml"], (k, "sender"))
    need(reader.replace("PERMISSION", permission).encode() == y["reader.yml"], (k, "reader"))
    return kind, permission


def histories(kind):
    # 1 = replacement, 0 = old retained and creation fails, - = skipped.
    for deletes in product("01", repeat=3):
        events, live, failed = "1", 0, False
        for i, deletion in enumerate(deletes, start=1):
            if failed and i != 2:
                events += "-"
                continue
            events += deletion
            if deletion == "1":
                live = i
            elif i != 3 or kind != "K":
                failed = True
        yield events, live, failed


def predict(kind, permission):
    exact, initial = [], []
    for i in range(4):
        groups = {p: defaultdict(int) for p in PHASES}
        for events, live, failed in histories(kind):
            if events[i] != "1":
                continue
            outcome = (1 if permission == "write" else 2) if failed and live == i else 4
            groups["saved"][events[:i + 1]] |= outcome
            if live == i:
                groups["sent"][events] |= outcome
        exact.append({})
        initial.append({})
        for p, choices in groups.items():
            masks = set(choices.values())
            exact[i][p] = "".join("1" if m in masks else "0" for m in range(8))
            # The receiver permission is fixed. No initial choice changes it.
            initial[i][p] = any(m & 1 for m in masks) and any(m & 2 for m in masks)
    return exact, initial


def cohort():
    raw = (D.parent / "v408/expected.json").read_bytes()
    need(sha(raw) == "efe0b0c964aec24e15facdadd14ce3c7d2449baf7b8611a4a9fa938011eed956",
         "prior input registration")
    old = json.loads(raw)
    rows = {}
    for k, stage, y, _ in selected():
        need(k not in rows and old[k][:2] == [stage, {n: sha(v) for n, v in y.items()}],
             (k, "input"))
        rows[k] = predict(*inspect(k, y))
    need(len(rows) == 40 and rows.keys() == old.keys(), "cohort")
    return rows


def snapshot():
    return {k: exact for k, (exact, _) in cohort().items()}


def initial_snapshot():
    return {k: common for k, (_, common) in cohort().items()}


if __name__ == "__main__":
    print(encode({"exact": snapshot(), "initial": initial_snapshot()}).decode(), end="")
