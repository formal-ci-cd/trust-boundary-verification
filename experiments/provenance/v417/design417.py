"""Four one-bit interventions on one fixed cross-run report, with a local same-text substitute."""

import hashlib
import json
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
PILOT = {"1110", "0110", "1010", "1100", "1111"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def encode(v):
    return (json.dumps(v, sort_keys=True, separators=(",", ":")) + "\n").encode()


def cases():
    source = b"""name: Notes
on: pull_request
permissions: {contents: read}
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > note.txt
      - uses: actions/upload-artifact@v4
        with: {name: report, path: note.txt}
"""
    fixed = json.loads(
        (D.parents[2] / "examples/receipt-dependencies/settings.json").read_bytes()
    )
    for fetch, write, read, replace in product((0, 1), repeat=4):
        k = f"{fetch}{write}{read}{replace}"
        reader = """name: Read
on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
jobs:
  inspect:
    runs-on: ubuntu-latest
    permissions: {actions: read, contents: RIGHTS}
    steps:
      - if: FETCH
        uses: actions/download-artifact@v4
        with:
          name: report
          path: .
          github-token: ${{ github.token }}
          run-id: ${{ github.event.workflow_run.id }}
      - if: REPLACE
        run: echo sample > note.txt
      - if: READ
        run: cat note.txt
"""
        # The local substitute must be writable even if no archive was downloaded.
        for label, value in [("FETCH", fetch), ("REPLACE", replace), ("READ", read)]:
            reader = reader.replace(label, str(bool(value)).lower())
        reader = reader.replace("RIGHTS", "write" if write else "read")
        policy = {
            **fixed,
            "classify_receipts": True,
            "track_received_paths": True,
            "trace_member_receipts": True,
        }
        use = {
            n: v
            for n, v in fixed.items()
            if n not in ("trace_run_pair", "trace_pr_placement", "classify_completions")
        }
        use.update(
            trace_lineage="object_0:note.txt", lineage_receipt=[1, 0], l2_site=[1, 2]
        )
        data = {
            "source.yml": source,
            "reader.yml": reader.encode(),
            "policy.json": encode(policy),
            "use.json": encode(use),
        }
        received_use = fetch and read and not replace
        questions = {
            "restored": fetch,
            "placed": fetch,
            "boundary": fetch and write,
            "gain": fetch and write,
            "plain": fetch and not write,
            "missing": not fetch,
            "shared_read": received_use,
            "same_history": received_use and write,
            "l2": received_use and write,
            "incorrect_use": False,
        }
        yield k, data, {n: int(v) for n, v in questions.items()}


def manifest():
    return {k: [{n: sha(x) for n, x in y.items()}, w] for k, y, w in cases()}


if __name__ == "__main__":
    print(encode(manifest()).decode(), end="")
