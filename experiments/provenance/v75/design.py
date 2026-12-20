"""Closed controls. No import from compiler, SMV, result logs or previous oracle."""

from hashlib import sha256
from itertools import product
from pathlib import Path
import json, sys


def store(p, value):
    with p.open("x") as f:
        json.dump(value, f, sort_keys=True, indent=2)
        f.write("\n")


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def trace(c, x, y):
    # A single successful generator, one object, initially empty shared store.
    # Origin is tracked independently of the string content.
    obj = None
    dirty = c["event"] == "pr"
    if c["save"]:
        name = "pkg-" + x if not c["cache"] else "pkg"
        obj = (name, "store/" + x, ("blue", dirty, "source"))
    target = x if c["relation"] == "same" else "blue" if c["relation"] == "fixed" else y
    accepted = None
    if c["receive"] and obj:
        name, version, member = obj
        if version == "store/" + target if c["cache"] else name == "pkg-" + target:
            accepted = member
    local = accepted
    if c["overwrite"]:
        local = ("blue", dirty, "local")
    if c["indirect"] and not c["allow"]:
        local = None
    used = bool(local and local[1] and local[2] == "source")
    right = c["right"] == "contents"
    l2 = used and right
    return dict(
        initial=True,
        saved=bool(obj),
        received=bool(accepted),
        dirty=bool(accepted and accepted[1]),
        l1=bool(accepted and accepted[1] and right),
        used=used,
        l2=l2,
        failed_use=l2 and c["fail"],
        normal_use=l2 and not c["fail"],
    )


def render(c, x, y, symbolic):
    # The two jobs and read site stay fixed when changing only the path/name.
    ctx = lambda key: "${{ steps.make.outputs." + key + " }}"
    need = lambda key: "${{ needs.produce.outputs." + key + " }}"
    target = x if c["relation"] == "same" else "blue" if c["relation"] == "fixed" else y
    part = ctx("x") if symbolic else x
    other = ctx("y") if symbolic else y
    dest = (
        (
            "blue"
            if c["relation"] == "fixed"
            else need("x" if c["relation"] == "same" else "y")
        )
        if symbolic
        else target
    )
    on = "pull_request" if c["event"] == "pr" else "push"
    if c["cache"]:
        save = "cache/save"
        restore = "cache/restore"
        a = "key: pkg"
        b = "key: pkg"
        src = "store/" + part
        dst = "store/" + (dest if c["relation"] == "independent" else target)
        read = "store/" + target + "/item.txt"
    else:
        save = "upload-artifact"
        restore = "download-artifact"
        a = "name: pkg-" + part
        b = "name: pkg-" + dest
        src = (
            "store/"
            + part
            + ("/" + other if c["relation"] == "independent" else "")
            + "/item.txt"
        )
        dst = "result"
        read = dst + "/item.txt"
    if c["source"] == "step":
        script = 'run: |\n          echo "x=$(make_label)" >> "$GITHUB_OUTPUT"\n          echo "y=$(other_label)" >> "$GITHUB_OUTPUT"'
    else:
        script = "uses: example/generate@v1"
    right = {
        "contents": "contents: write",
        "read": "contents: read",
        "issues": "issues: write",
    }[c["right"]]
    gate = lambda active: "" if active else "        if: false\n"
    text = f"""on: {on}
jobs:
  produce:
    runs-on: ubuntu-latest
    permissions: {{contents: read}}
    outputs:
      x: {ctx("x")}
      y: {ctx("y")}
    steps:
      - id: make
        {script}
      - uses: actions/{save}@v4
{gate(c["save"])}        with:
          {a}
          path: {src}
  consume:
    runs-on: ubuntu-latest
    needs: produce
    permissions: {{{right}}}
    steps:
      - uses: actions/{restore}@v4
{gate(c["receive"])}        with:
          {b}
          path: {dst}
      - run: echo blue > {read if c["overwrite"] else "other.txt"}
"""
    if c["indirect"]:
        text += "      - run: make\n"
    text += (
        "      - run: |\n          cat "
        + ("derived.txt" if c["indirect"] else read)
        + "\n"
    )
    if c["fail"]:
        text += "          exit 1\n"
    return text


def generate(root):
    root.mkdir()
    rows = {}
    for cache, source in product((False, True), ("step", "action")):
        for family, event, right, overwrite, save, receive, flow, fail in [
            ("full", *v)
            for v in product(
                ("pr", "push"),
                ("contents", "issues", "read"),
                (False, True),
                (True,),
                (True,),
                ("direct", "free", "off"),
                (False, True),
            )
        ] + [
            (
                name,
                "pr",
                "contents",
                False,
                name != "no-save",
                name != "no-get",
                "direct",
                False,
            )
            for name in ["no-save", "no-get", "fixed", "independent"]
        ]:
            # The consumer must have a fixed literal read location in the Cache series.
            if family == "independent" and cache:
                continue
            relation = family if family in ("fixed", "independent") else "same"
            c = dict(
                cache=cache,
                source=source,
                event=event,
                right=right,
                overwrite=overwrite,
                save=save,
                receive=receive,
                indirect=flow != "direct",
                allow=flow != "off",
                fail=fail,
                relation=relation,
            )
            base = "-".join(
                [
                    "cache" if cache else "artifact",
                    source,
                    family,
                    event,
                    right,
                    "replace" if overwrite else "keep",
                    flow,
                    "fail" if fail else "ok",
                ]
            )
            for x, y in product(
                ("blue", "red"),
                ("blue", "red") if relation == "independent" else ("red",),
            ):
                for symbolic in [False, True]:
                    name = (
                        base + "-" + x + "-" + y + ("-sym" if symbolic else "-concrete")
                    )
                    p = root / (name + ".yml")
                    with p.open("x") as f:
                        f.write(render(c, x, y, symbolic))
                    rows[name] = dict(
                        spec=c,
                        sha=sha(p),
                        x=x,
                        y=y,
                        symbolic=symbolic,
                        family=family,
                        expected=trace(c, x, y),
                    )
    store(root / "plan.json", rows)
    print(len(rows), len(set(r["sha"] for r in rows.values())), sha(root / "plan.json"))


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
