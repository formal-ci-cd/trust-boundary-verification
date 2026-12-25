"""Enumerate possible surviving generation and sender outcome, independently of generated predicates."""

import sys
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v411"))
import json

from design411 import encode, sha
from design411 import inputs as single

MODES = ["skip", "conflict", "free", "split-free", "fixed", "split-fixed"]


def build(mode, allowed, rights):
    y = single("free", 0, rights, False)
    src = y["source.yml"].decode()
    src = src[: src.index("  prepare:")] + src[src.index("  publish:") :]
    src = src.replace(
        "      - run: echo sample > note.txt",
        "      - run: |\n          echo first > first.txt\n          echo second > second.txt",
    ).replace("path: note.txt", "path: first.txt")
    src += "      - if: " + ("false" if mode == "skip" else "true") + "\n"
    src += (
        "        uses: actions/upload-artifact@v4\n        continue-on-error: "
        + str(bool(allowed)).lower()
        + "\n"
    )
    src += "        with:\n          name: report\n          path: second.txt\n"
    if mode not in ("skip", "conflict"):
        src += "          overwrite: true\n"
    cfg = json.loads(y["settings.json"])
    cfg["classify_receipts"] = True
    cfg["split_artifact_overwrite"] = mode.startswith("split-")
    cfg["assume_overwrite_delete"] = mode.endswith("fixed")
    return {**y, "source.yml": src.encode(), "settings.json": encode(cfg)}


def outcomes(mode, allowed, rights):
    old = (0, rights[0] if allowed else rights[1])
    new = (1, rights[0])
    possible = (
        [(0, rights[0])]
        if mode == "skip"
        else [old]
        if mode == "conflict"
        else [new]
        if mode.endswith("fixed")
        else [old, new]
    )
    # Only the first saved entry can still have more than one continuation.
    expected = {
        "no_pr_object_restored": True,
        "no_pr_artifact_boundary": any(p == "w" for i, p in possible),
        "no_boundary_outcome_saved_entry_branch": len({p for i, p in possible}) > 1,
        "no_boundary_outcome_sent_entry_branch": False,
    }
    for i, phase in product((0, 1), ("saved", "sent")):
        paths = [(j, p) for j, p in possible if (phase == "saved" and i == 0) or j == i]
        ends = {
            ("gain" if p == "w" else "plain") if i == j else "missing" for j, p in paths
        }
        prefix = f"no_delivery_object_{i}_{phase}"
        expected[prefix] = bool(ends)
        for label, target in {
            "gain": {"gain"},
            "plain": {"plain"},
            "missing": {"missing"},
            "gain_missing": {"gain", "missing"},
            "plain_missing": {"plain", "missing"},
            "both_received": {"gain", "plain"},
            "three": {"gain", "plain", "missing"},
            "stuck": {"stuck"},
        }.items():
            expected[prefix + "_entry_" + label] = target <= ends
    return expected


def cases():
    for mode, allowed, rights in product(MODES, (0, 1), ("rr", "rw", "wr", "ww")):
        yield (
            f"{mode}-{allowed}-{rights}",
            build(mode, allowed, rights),
            outcomes(mode, allowed, rights),
        )


def snapshot():
    return {k: [{n: sha(b) for n, b in y.items()}, w] for k, y, w in cases()}


if __name__ == "__main__":
    print(encode(snapshot()).decode(), end="")
