"""Synthetic release-independent fixtures, checking failure position and termination."""

from pathlib import Path
from itertools import product
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v79"))
from design import canonical, sha, fixture


def reference(x):
    # Sequential order of just the two lifecycle points.
    active = x["store"] and x["failure"] != "before"
    succeeded = x["failure"] not in ("before", "after")
    saved = active and (succeeded or x["kind"] != "post")
    trigger = x["enabled"] and x["gate"] in (
        "all",
        "success" if succeeded else "failure",
    )
    visible = x["kind"] == "artifact" or x["origin"] == "main"
    delivered = trigger and visible and saved
    return dict(
        initial=True,
        done=succeeded,
        failed=not succeeded,
        saved=saved,
        received=delivered,
        placed=delivered,
        after_failure=delivered and not succeeded,
        fork_placement=delivered and x["origin"] == "fork",
        scoped=delivered and x["origin"] == "fork" and x["write"],
        detached=False,
    )


def files(x):
    base = fixture(
        dict(
            medium=x["kind"],
            origin=x["origin"],
            label="amber",
            enabled=x["enabled"],
            create=True,
            save=x["store"],
            receive=True,
            after="keep",
            permission="write" if x["write"] else "read",
        )
    )
    p = base["source.yml"].decode()
    if x["kind"] == "post":
        p = p.replace("actions/cache/save@", "actions/cache@")
    # No synthetic command is ever run.
    before, _, after = p.partition("        run: echo amber > container/sample.txt\n")
    if not _:
        raise ValueError("template")
    marker = "      - run: exit 1\n"
    if x["failure"].endswith("_continue"):
        marker += "        continue-on-error: true\n"
    noop = "      - run: echo normal\n"
    base["source.yml"] = (
        before
        + _
        + (marker if x["failure"].startswith("before") else noop)
        + after
        + (marker if x["failure"].startswith("after") else noop)
    ).encode()
    reader = base["reader.yml"].decode()
    gate = (
        "true"
        if x["gate"] == "all"
        else f"github.event.workflow_run.conclusion == '{x['gate']}'"
    )
    if x["level"] == "job":
        reader = reader.replace("  reader:\n", "  reader:\n    if: " + gate + "\n")
    else:
        reader = reader.replace("      - if: true", "      - if: " + gate)
    base["reader.yml"] = reader.encode()
    return base


def design():
    yes = [True, False]
    dims = dict(
        kind=["artifact", "save", "post"],
        origin=["fork", "main"],
        failure=["none", "before", "after", "before_continue", "after_continue"],
        store=yes,
        enabled=yes,
        gate=["all", "success", "failure"],
        level=["job", "step"],
        write=yes,
    )
    for i, values in enumerate(product(*dims.values())):
        x = dict(zip(dims, values, strict=True))
        yield (
            f"u{i:04d}",
            dict(
                options=x,
                expected=reference(x),
                files={n: sha(v) for n, v in files(x).items()},
            ),
        )


if __name__ == "__main__":
    d = dict(design())
    path = Path(sys.argv[1])
    with path.open("xb") as f:
        f.write(canonical(d))
    print(len(d), sha(path.read_bytes()))
