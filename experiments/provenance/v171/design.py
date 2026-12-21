"""Expected transitions for two separate, inert upload attempts."""

import json
import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import digest, dump, inputs, need

KINDS = ("regular", "absent", "hidden", "excluded", "skip")
PROFILES = ("none", "target", "global")


def attempts(left, right, action, always, profile):
    # A failed step can be followed by an always() step, but a disallowed transition
    # cannot be crossed by invoking any later step. A skipped step never attempts.
    flags = {
        "start": True,
        "first": False,
        "target": False,
        "finish": False,
        "save": False,
        "p2": False,
        "write": False,
    }
    failed = False
    for key, shape, requires in [
        ("first", left, profile == "global"),
        ("target", right, profile != "none"),
    ]:
        if shape == "skip" or (failed and not always):
            continue
        if requires and shape == "absent":
            return flags
        flags[key] = True
        if key == "first":
            failed = shape != "regular" and action == "error"
        elif shape == "regular":
            flags["p2"] = flags["save"] = flags["write"] = True
    flags["finish"] = True
    return flags


def upload(name, shape, rule, always):
    path = ("." if shape == "hidden" else "") + name + ".txt"
    create = "echo noop" if shape == "absent" else "echo card > " + path
    if shape == "excluded":
        path = "|\n            " + path + "\n            !" + path
    guard = "false" if shape == "skip" else ("always()" if always else "true")
    return f"""      - run: {create}
        if: always()
      - uses: actions/upload-artifact@v4
        if: {guard}
        continue-on-error: {str(rule == "continue").lower()}
        with:
          name: {name}
          path: {path}
          if-no-files-found: {"warn" if rule == "warn" else "error"}
"""


def document(left, right, action, always, profile):
    source = (
        "    steps:\n"
        + upload("earlier", left, action, False)
        + upload("parcel", right, "warn", always)
    )
    dest = """    permissions: {actions: read, contents: write}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: parcel
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}
          path: inbox
"""
    files = inputs("pull_request", True, source, dest)
    settings = json.loads(files["settings.json"])
    settings["trace_upload_presence"] = True
    if profile == "target":
        settings["assume_upload_input_at"] = ["source.yml:jobs.send.steps[3]"]
    if profile == "global":
        settings["assume_upload_input"] = True
    files["settings.json"] = json.dumps(settings, sort_keys=True).encode()
    return files


def plan():
    data = {}
    for i, v in enumerate(
        product(KINDS, KINDS, ["warn", "error", "continue"], [False, True])
    ):
        if v[1] == "skip" and v[3]:
            continue
        for scope in PROFILES:
            spec = (*v, scope)
            hashes = {k: digest(b) for k, b in document(*spec).items()}
            data[f"u{i:03d}-{scope}"] = {
                "params": list(spec),
                "files": hashes,
                "expected": attempts(*spec),
            }
    need(
        len(data) == len({tuple(x["files"].values()) for x in data.values()}) == 405,
        "duplicates",
    )
    return data


if __name__ == "__main__":
    p = Path(sys.argv[1])
    dump(p, plan())
    print(digest(p.read_bytes()))
