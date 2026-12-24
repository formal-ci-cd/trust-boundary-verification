"""Predeclare inert paired controls for restoration and repository equality."""

import json
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v297"))

from panel297 import encode, inputs

ORIGIN = "github.event.workflow_run.head_repository.full_name"
LOCAL = "github.repository"
EQUAL = ORIGIN + " == " + LOCAL
GUARDS = {
    "identity": (EQUAL, "local"),
    "reverse": (LOCAL + " == " + ORIGIN, "local"),
    "different": (ORIGIN + " != " + LOCAL, "fork"),
    "negated": ("${{ !(" + LOCAL + " != " + ORIGIN + ") }}", "local"),
    "conjunct": (
        "github.event.workflow_run.event == 'pull_request' && "
        + EQUAL
        + " && github.event.workflow_run.conclusion == 'success'",
        "local",
    ),
    "alternative": (
        EQUAL + " || github.event.workflow_run.event == 'pull_request'",
        "both",
    ),
}


def data():
    for fork, write in product([False, True], repeat=2):
        for kind, (guard, allowed) in {
            **GUARDS,
            "base": ("true", "both"),
            "moved": ("true", "both"),
            "stopped": ("false", "neither"),
        }.items():
            for pos in ("job", "step") if kind in GUARDS else ("job",):
                files = inputs("A01" if write else "A02")
                cfg = json.loads(files["settings.json"])
                cfg["runs"][0]["fork"] = fork
                files["settings.json"] = encode(cfg)
                text = files["reader.yml"].decode()
                if pos == "job":
                    text = text.replace("if: true", "if: " + guard)
                else:
                    text = text.replace(
                        "- id: receive", "- id: receive\n        if: " + guard
                    )
                if kind == "moved":
                    text = text.replace("path: inbox", "path: other")
                files["reader.yml"] = text.encode()
                hit = allowed in ("both", "fork" if fork else "local")
                receipt = fork and hit
                key = f"{int(fork)}{int(write)}-{pos}-{kind}"
                yield (
                    key,
                    files,
                    [fork, fork, receipt, receipt and write, receipt and write, hit],
                )


def registry():
    return {
        k: {"hashes": {n: sha256(t).hexdigest() for n, t in f.items()}, "expected": e}
        for k, f, e in data()
    }


if __name__ == "__main__":
    d = registry()
    print(
        sha256(encode(d)).hexdigest(),
        len(d),
        [sum(x) for x in zip(*(v["expected"] for v in d.values()), strict=True)],
    )
