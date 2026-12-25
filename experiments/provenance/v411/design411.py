"""Collision-free controls. Sets here describe possible endings *from one fixed entry*."""

import hashlib
import json
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
EX = D.parents[2] / "examples/receipt-dependencies"
FORMS = ("free", "before", "always", "after")
PILOT = {f + "-0-rw-variable" for f in FORMS} | {
    "free-0-ww-variable",
    "free-1-wr-variable",
    "free-0-rw-fixed",
    "after-0-rr-variable",
}


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def prediction(form, allow, permissions, vary):
    # Conditional on report having been saved. Checkout is the only remaining sender uncertainty.
    can_fail = vary and not allow and form != "before"
    together = can_fail and form in ("free", "after")
    loss = {"none"} if vary else set()
    s = {"success"} | loss
    f = {"failure"} | loss
    sent = [s] + ([f] if can_fail else [])
    saved = sent + [s | f] if together else sent
    write = {
        n for n, p in zip(("success", "failure"), permissions, strict=True) if p == "w"
    }
    result = {}
    for at, options in (("saved", saved), ("sent", sent)):

        def possible(pair, options=options):
            return any(pair <= ends for ends in options)

        def split(a, b, options=options):
            return any(bool(ends & a) and bool(ends & b) for ends in options)

        read = {"success", "failure"} - write
        prefix = at + "_"
        result[prefix + "success"] = possible({"success"})
        result[prefix + "failure"] = possible({"failure"})
        result[prefix + "none"] = possible({"none"})
        result[prefix + "both"] = possible({"success", "failure"})
        result[prefix + "triple"] = possible({"success", "failure", "none"})
        result[prefix + "write_none"] = split(write, {"none"})
        result[prefix + "write_read"] = split(write, read)
        result["no_boundary_outcome_" + at + "_entry_branch"] = split(
            write, read | {"none"}
        )
    result["no_pr_object_restored"] = True
    result["no_pr_artifact_boundary"] = bool(write & set.union(*saved))
    result["joint"] = False
    return {n: int(v) for n, v in result.items()}


def inputs(form, allow, permissions, vary):
    src = """name: Notes
on: pull_request
permissions: {contents: read}
jobs:
  prepare:
"""
    if form == "after":
        src += "    needs: publish\n"
    src += (
        """    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        continue-on-error: """
        + str(bool(allow)).lower()
        + "\n  publish:\n"
    )
    if form in ("before", "always"):
        src += "    needs: prepare\n"
    if form == "always":
        src += "    if: always()\n"
    src += """    runs-on: ubuntu-latest
    steps:
      - run: echo sample > note.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report
          path: note.txt
"""
    permissions = iter(permissions)
    lines = (EX / "reader.yml").read_text().splitlines(keepends=True)
    reader = "".join(
        "    permissions: {actions: read, contents: "
        + ("write" if next(permissions) == "w" else "read")
        + "}\n"
        if line.startswith("    permissions:")
        else line
        for line in lines
    )
    opts = json.loads((EX / "settings.json").read_bytes())
    if vary:
        del opts["operation_outcome"]
    return {
        "source.yml": src.encode(),
        "reader.yml": reader.encode(),
        "settings.json": encode(opts),
    }


def cases():
    for args in product(FORMS, (0, 1), ("rr", "rw", "wr", "ww"), (True, False)):
        f, a, p, v = args
        yield (
            f"{f}-{a}-{p}-" + ("variable" if v else "fixed"),
            inputs(*args),
            prediction(*args),
        )


def registration():
    return {k: [{n: sha(blob) for n, blob in y.items()}, p] for k, y, p in cases()}


if __name__ == "__main__":
    print(encode(registration()).decode(), end="")
