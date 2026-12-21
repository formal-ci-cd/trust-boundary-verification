"""A distinct earlier upload may prevent the target upload from being reached."""

import itertools
import json
import sys
from pathlib import Path

from ablation import OBJECTS, build, check, record, sha, verify, witness

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import bits, inputs


def design():
    for present, attempt, error in itertools.product([False, True], repeat=3):
        prefix = "      - run: echo card > first.txt\n" if present else ""
        source = (
            "    steps:\n"
            + prefix
            + f"""      - if: {str(attempt).lower()}
        uses: actions/upload-artifact@v4
        with:
          path: first.txt
          name: first
          if-no-files-found: {"error" if error else "warn"}
      - run: echo card > card.txt
      - uses: actions/upload-artifact@v4
        with:
          name: card
          path: card.txt
"""
        )
        reader = """    permissions: {actions: read, contents: read}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: card
          github-token: ${{ github.token }}
          run-id: ${{ github.event.workflow_run.id }}
          path: incoming
"""
        files = inputs("pull_request", True, source, reader)
        for assume in [False, True]:
            ok = present or not attempt or not (error or assume)
            yield (
                bits(present, attempt, error, assume),
                files,
                ["--assume-upload-input"] if assume else [],
                bits(True, ok, ok, False),
            )


def main(d, b=None, pin=None):
    items = list(design())
    plan = {
        k: {"files": {n: sha(x) for n, x in f.items()}, "args": flags, "expected": e}
        for k, f, flags, e in items
    }
    p = d / "plan.json"
    if not b:
        d.mkdir()
        record(p, plan)
        print(sha(p.read_bytes()))
        return
    check(sha(p.read_bytes()) == pin and plan == json.loads(p.read_bytes()), "plan")
    rows = {}
    for k, f, flags, e in items:
        wd = d / k
        m = build(b, wd, f, False, ["--trace-pr-placement", "objects", *flags])
        check(isinstance(m, dict), k)
        ctl = verify(b, wd, OBJECTS, False)
        bdd = verify(b, wd, OBJECTS, True)
        rows[k] = {"ctl": ctl, "bdd": bdd, "expected": e}
        if ctl[2] == "1":
            rows[k]["trace"] = witness(wd, m)
    print([(k, row["ctl"], row["expected"]) for k, row in rows.items()])
    record(d / "control.json", {"plan": pin, "rows": rows})


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        *([Path(sys.argv[2]).resolve(), sys.argv[3]] if len(sys.argv) > 2 else []),
    )
