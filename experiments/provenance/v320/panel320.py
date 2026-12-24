"""Synthetic prefix trees for saved-state and completed-source questions."""

import json
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import product

WRITERS = ("hazel", "willow")
READERS = ("onpass", "onfail")
PAIR = tuple(product((False, True), repeat=2))
ORDERS = {"free": (0, 1), "left": (0,), "right": (1,)}
ARMS = ("optional", "success", "preselected")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


@dataclass(frozen=True)
class Case:
    order: str
    replace: tuple
    tolerate: tuple
    request: tuple
    send: bool
    accept: tuple

    def histories(self, arm):
        """At C-entry only the first upload is complete. At D-entry both jobs ended."""
        for first in ORDERS[self.order]:
            second = 1 - first
            choices = [False]
            if self.replace[second]:
                choices = [True] if arm == "success" else [False, True]
            for installed in choices:
                surviving = second if installed else first
                failed = not installed and not self.tolerate[second]
                low = not (self.request[surviving] and self.send)
                gain = low and self.accept[int(failed)]
                at_save = (first, installed if arm == "preselected" else None)
                completed = (first, installed, surviving, failed)
                yield at_save, completed, gain

    def predict(self, arm):
        answer = {}
        for obs in ("receipt", "boundary"):
            early, late = defaultdict(set), defaultdict(set)
            for saved, done, gain in self.histories(arm):
                hit = obs == "receipt" or gain
                early[saved].add(hit)
                late[done].add(hit)
            answer[obs] = {
                "C": classify(early.values(), late.values()),
                "D": classify(late.values(), []),
            }
        return answer

    def files(self):
        level = ("read", "write")
        src = "name: Orchard\non: pull_request\njobs:\n"
        for i, name in enumerate(WRITERS):
            src += f"  {name}:\n    runs-on: ubuntu-latest\n"
            if i not in ORDERS[self.order]:
                src += f"    needs: {WRITERS[1 - i]}\n"
            src += f"""    permissions: {{contents: {level[self.request[i]]}}}
    steps:
      - run: echo {name} > report.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(self.tolerate[i]).lower()}
        with:
          name: garden-note
          path: report.txt
          overwrite: {str(self.replace[i]).lower()}
"""
        dst = "name: Display\non:\n  workflow_run:\n    workflows: [Orchard]\n    types: [completed]\njobs:\n"
        for i, name in enumerate(READERS):
            conclusion = ("success", "failure")[i]
            dst += f"""  {name}:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == '{conclusion}'
    permissions: {{actions: read, contents: {level[self.accept[i]]}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: garden-note
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
        shared = {
            "base_branch": "main",
            "default_branch": "main",
            "head_branch": "feature",
            "runner_os": "Linux",
        }
        cfg = {
            "runs": [
                dict(shared, run="run0", event="pull_request", fork=True),
                dict(shared, run="run1", event="workflow_run", workflow_present=True),
            ],
            "repository_visibility": "private",
            "repository_default_write": False,
            "send_write_tokens": self.send,
            "disable_cancel_input": True,
            "operation_outcome": True,
            "require_artifact_selection": True,
            "cache_inventory_complete": True,
            "trace_run_pair": [0, 1],
            "trace_pr_placement": "boundary",
            "classify_completions": True,
            "trace_write_scopes": ["contents"],
        }
        return {
            "source.yml": src.encode(),
            "reader.yml": dst.encode(),
            "settings.json": encode(cfg),
        }


def classify(entries, later):
    # Nonterminal idle is always available. Every prefix can finish.
    classes = ({True}, {False}, {True, False}, set())
    visible = list(entries) + list(later)
    return {
        "seen": bool(visible),
        "any": [cls in visible for cls in classes],
        "entry": [cls in entries for cls in classes],
        "trap": False,
        "stall": True,
        "all_y": bool(visible) and all(v == {True} for v in visible),
    }


def cases():
    writers = [(pair, True) for pair in PAIR] + [((True, True), False)]
    for order, replace, tolerate, (request, send), accept in product(
        ORDERS, PAIR, PAIR, writers, PAIR
    ):
        key = (
            order
            + "-"
            + "".join(
                str(int(b)) for b in (*replace, *tolerate, *request, send, *accept)
            )
        )
        yield key, Case(order, replace, tolerate, request, send, accept)


def data():
    for key, case in cases():
        files = case.files()
        row = {arm: case.predict(arm) for arm in ARMS}
        row["hashes"] = {p: sha256(v).hexdigest() for p, v in files.items()}
        cfg = json.loads(files["settings.json"])
        cfg["assume_overwrite_delete"] = True
        row["success_config"] = sha256(encode(cfg)).hexdigest()
        yield key, files, row


def registry():
    return {k: r for k, _, r in data()}


if __name__ == "__main__":
    rows = registry()
    print(len(rows), sha256(encode(rows)).hexdigest())
