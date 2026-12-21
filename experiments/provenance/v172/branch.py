"""Two explicit equivalence classes of a synthetic branch name."""

import itertools
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v171"), str(V / "v156")]
from fixtures156 import digest, dump, inputs, need


def condition(mask):
    return [
        "github.head_ref == 'topic' && github.head_ref != 'topic'",
        "github.head_ref == 'topic'",
        "github.head_ref != 'topic'",
        "github.head_ref == 'topic' || github.head_ref != 'topic'",
    ][mask]


def files(prior, later, mode, fixed):
    src = f"""    steps:
      - if: {condition(prior)}
        run: echo note > earlier.txt
      - uses: actions/upload-artifact@v4
        with:
          name: note
          path: earlier.txt
          if-no-files-found: warn
      - run: echo dot > .hidden
      - if: {condition(later)}
        run: echo card > card.txt
      - uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: |
            .hidden
            card.txt
          if-no-files-found: warn
"""
    dst = """    permissions: {actions: read, contents: write}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: parcel
          path: inbox
          github-token: ${{ github.token }}
          run-id: ${{ github.event.workflow_run.id }}
"""
    f = inputs("pull_request", True, src, dst)
    cfg = json.loads(f["settings.json"])
    cfg["trace_upload_presence"] = True
    if fixed != "free":
        cfg["runs"][0]["head_branch"] = fixed
    if mode == "target":
        cfg["assume_upload_input_at"] = ["source.yml:jobs.send.steps[4]"]
    if mode == "global":
        cfg["assume_upload_input"] = True
    f["settings.json"] = json.dumps(cfg, sort_keys=True).encode()
    return f


def expected(prior, later, mode, fixed):
    flags = {}
    for b, bit in [("topic", 1), ("other", 2)]:
        allowed = fixed in ("free", b)
        passes = allowed and (mode != "global" or bool(prior & bit))
        restored = passes and bool(later & bit)
        flags.update(
            {
                b + "_start": allowed,
                b + "_attempt": passes,
                b + "_finish": passes,
                b + "_save": restored,
                b + "_p2": restored,
            }
        )
    for x in ["start", "attempt", "finish", "save", "p2"]:
        flags[x] = flags["topic_" + x] or flags["other_" + x]
    flags["write"] = flags["p2"]
    return flags


def registry():
    rows = {}
    for v in itertools.product(
        range(4), range(4), ["none", "target", "global"], ["free", "topic", "other"]
    ):
        key = "-".join(map(str, v))
        rows[key] = {
            "params": list(v),
            "expected": expected(*v),
            "files": {k: digest(f) for k, f in files(*v).items()},
        }
    need(len(rows) == 144, "size")
    return rows


if __name__ == "__main__":
    path = Path(sys.argv[1])
    dump(path, registry())
    print(digest(path.read_bytes()))
