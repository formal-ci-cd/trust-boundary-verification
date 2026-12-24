"""Inert JSON-compatible YAML controls. No actions, shell fragments or workflows are executed."""

import json
from hashlib import sha256
from itertools import product


def data(obj):
    return (
        json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    ).encode()


def sha(b):
    return sha256(b).hexdigest()


def record(
    key, steps, expected, action=None, extra=None, runner="ubuntu-latest", **more
):
    flow = {"on": "push", "jobs": {"build": {"runs-on": runner, "steps": steps}}}
    options = {
        "operation_outcome": True,
        "disable_cancel_input": True,
        "require_artifact_selection": True,
        "trace_object_receipts": True,
        "cache_inventory_complete": True,
    }
    files = {"source.yml": data(flow), "settings.json": data(options)}
    args = list(extra or [])
    if action is not None:
        files["action.yml"] = data(
            {
                "name": "Copy",
                "description": "Inert controls",
                "runs": {"using": "composite", "steps": action},
            }
        )
        files["actions.json"] = data(
            {"lab/copy@v1": {"path": "action.yml", "sha256": sha(files["action.yml"])}}
        )
        args += ["--composite-sources", "actions.json"]
    return key, files, {"expected": expected, "args": args, **more}


def step(script, **extra):
    return {"run": script, "shell": "bash", **extra}


def upload(name, path="note.txt", **extra):
    return {
        "uses": "actions/upload-artifact@v4",
        "with": {"name": name, "path": path},
        **extra,
    }


def name_step(id, condition, guard):
    source = step('echo "tone=blue" >> "$GITHUB_OUTPUT"', id=id, **{"if": condition})
    put = upload("pkg-${{ steps." + id + ".outputs.tone }}")
    if guard:
        put["if"] = f"steps.{id}.outcome == '{guard}'"
    return [source, step("echo note > note.txt"), put]


def composite():
    for enabled, emit, guard in product(
        product((False, True), repeat=2), (False, True), ("", "success", "skipped")
    ):
        printed = emit and guard != "skipped" or not emit and guard != "success"
        hits = [i for i, v in enumerate(enabled) if v and printed]
        expected = [f"{3 + 3 * i}:pkg-{'blue' if emit else ''}" for i in hits[:1]]
        key = (
            "local-"
            + "".join(str(int(x)) for x in (*enabled, emit))
            + "-"
            + (guard or "all")
        )
        caller = [step('echo "tone=outer" >> "$GITHUB_OUTPUT"', id="emit")]
        flat = caller.copy()
        for i, on in enumerate(enabled):
            row = name_step(f"producer{i}", emit and on, guard)
            if not on:
                row[1]["if"] = False
                row[2]["if"] = f"(false) && ({row[2]['if']})" if guard else False
            flat.extend(row)
        yield record(key + "-plain", flat, expected, pair=key)
        for variant, id in [("copy", "emit"), ("renamed", "value42")]:
            body = name_step(
                id, "runner.os == '" + ("Linux" if emit else "Windows") + "'", guard
            )
            calls = caller + [
                {"uses": "lab/copy@v1", **({} if on else {"if": False})}
                for on in enabled
            ]
            yield record(key + "-" + variant, calls, expected, action=body, pair=key)
    for variant in ("plain", "copy"):
        for kind, expr in [
            ("bare", "${{ steps.emit.outputs.tone }}"),
            ("decorated", "pkg-${{ steps.emit.outputs.tone }}"),
        ]:
            for mode, producer in product(
                ("default", "producer", "external"), ("marked", "opaque", "missing")
            ):
                script = {
                    "marked": 'echo "tone=$(generate)" >> "$GITHUB_OUTPUT"',
                    "opaque": "python build.py",
                    "missing": "echo done",
                }[producer]
                body = [
                    step(script, id="emit"),
                    step("echo note > note.txt"),
                    upload(expr),
                ]
                key = f"symbolic-{kind}-{mode}-{producer}"
                extra = [] if mode == "default" else ["--path-model", mode]
                yield record(
                    key + "-" + variant,
                    body if variant == "plain" else [{"uses": "lab/copy@v1"}],
                    "conditional",
                    action=None if variant == "plain" else body,
                    extra=extra,
                    pair=key,
                )
    for key, value in {
        "absent": "${{ steps.other.outputs.tone }}",
        "self": "${{ steps.current.outputs.tone }}",
        "forward": "${{ steps.later.outputs.tone }}",
        "index": "${{ steps['emit'].outputs.tone }}",
        "two": "${{ steps.emit.outputs.tone }}-${{ steps.emit.outputs.tone }}",
        "upper": "${{ STEPS.emit.outputs.tone }}",
    }.items():
        body = [
            step('echo "tone=blue" >> "$GITHUB_OUTPUT"', id="emit"),
            upload(value, id="current"),
            step("echo done", id="later"),
        ]
        yield record("reject-" + key, [{"uses": "lab/copy@v1"}], "reject", action=body)
    for key, extra in [
        ("clash", step("echo done", id="index0")),
        ("tap", step("echo ${{ steps.index0.outputs.tone }}")),
        ("tap-index", step("echo ${{ steps['index0'].outcome }}")),
        ("dynamic", step("echo done", id="${{ matrix.label }}")),
    ]:
        yield record(
            "reject-" + key,
            [{"uses": "lab/copy@v1"}, extra],
            "reject",
            action=name_step("emit", "runner.os == 'Linux'", ""),
        )


def matrix(
    key,
    script,
    expected,
    *,
    event="push",
    runner="ubuntu-latest",
    shell=None,
    scope="step",
    **extra,
):
    row = step(script, id="choose")
    row.pop("shell")
    src = {
        "runs-on": runner,
        "outputs": {"pick": "${{ steps.choose.outputs.pick }}"},
        "steps": [row],
    }
    dst = {
        "needs": "prepare",
        "runs-on": "ubuntu-latest",
        "strategy": {"matrix": {"pick": "${{ fromJSON(needs.prepare.outputs.pick) }}"}},
        "steps": [step("echo ready > note.txt"), upload("${{ matrix.pick }}")],
    }
    flow = {"on": [event], "jobs": {"prepare": src, "build": dst}}
    if shell:
        if scope == "step":
            row["shell"] = shell
        else:
            (src if scope == "job" else flow)["defaults"] = {"run": {"shell": shell}}
    files = {
        "source.yml": data(flow),
        "settings.json": data(
            {
                "operation_outcome": True,
                "disable_cancel_input": True,
                "cache_inventory_complete": True,
            }
        ),
    }
    return key, files, {"expected": expected, "args": [], "matrix": True, **extra}


def matrices():
    first = """ROWS='["blue"]'"""
    last = """ROWS='["red"]'"""
    out = 'echo "pick=$ROWS" >> "$GITHUB_OUTPUT"'
    direct = """echo 'pick=["blue"]' >> "$GITHUB_OUTPUT" """
    gate = "if [ \"${{ github.event_name }}\" = 'push' ]; then"
    emit = f"{first}\n{out}"
    for event in ("push", "pull_request"):
        e = "blue" if event == "push" else "red"
        cases = {
            "direct": (direct, "blue"),
            "var": (emit, "blue"),
            "braces": (emit.replace("$ROWS", "${ROWS}"), "blue"),
            "printf": (
                first + "\n" + """printf 'pick=%s\\n' "$ROWS" >> "$GITHUB_OUTPUT" """,
                "blue",
            ),
            "reassigned": (f"{first}\n{last}\n{out}", "red"),
            "reissued": (f"{first}\n{out}\n{last}\n{out}", "red"),
            "later": (f"{first}\n{out}\n{last}", "blue"),
            "branches": (f"{gate}\n{first}\nelse\n{last}\nfi\n{out}", e),
            "default": (f"{last}\n{gate}\n{first}\nfi\n{out}", e),
            "override": (
                f"{gate}\n{last}\nelse\n{first}\nfi\n{first}\n{out}",
                "blue",
            ),
            "issued_inside": (
                f"{gate}\n{first}\n{out}\nelse\n{last}\n{out}\nfi",
                e,
            ),
        }
        for k, (script, expected) in cases.items():
            yield matrix("matrix-" + event + "-" + k, script, [expected], event=event)
    for command in ("bash", "sh", "cmd", "pwsh", "python", "custom {0}"):
        for scope in ("step", "job", "workflow"):
            good = command in ("bash", "sh")
            yield matrix(
                f"shell-{command.split()[0]}-{scope}",
                emit,
                ["blue"] if good else "reject",
                shell=command,
                scope=scope,
            )
    yield matrix("shell-windows-default", emit, "reject", runner="windows-latest")
    yield matrix(
        "shell-windows-bash", emit, ["blue"], runner="windows-latest", shell="bash"
    )
    for name, script in {
        "unquoted": 'ROWS=["blue"]\n' + out,
        "broken": 'ROWS="["blue"]"\n' + out,
        "unknown": 'ROWS="$UNBOUND"\n' + out,
        "unset": out,
        "partial": f"{gate}\n{first}\nfi\n{out}",
        "read": f"{first}\nROWS=$(cat note.txt)\n{out}",
        "merge_read": f"{first}\n{gate}\nROWS=$(cat note.txt)\nfi\n{out}",
        "concat": emit.replace("pick=$ROWS", "pick=more$ROWS"),
        "override_file": f"{first}\nGITHUB_OUTPUT=unknown\n{out}",
        "mixedcase": "\n".join((first, out, direct.replace("pick=", "PICK="))),
        "non_json": emit.replace('["blue"]', "blue"),
        "printf_unquoted": first
        + "\n"
        + """printf 'pick=%s\\n' $ROWS >> "$GITHUB_OUTPUT" """,
        "opaque": "python generate.py",
        "altered": f'{first}\nROWS="$OTHER"\n{out}',
    }.items():
        yield matrix("guard-" + name, script, "reject")


def panel():
    return [*composite(), *matrices()]


def registry():
    rows = panel()
    out = {
        key: {**spec, "hashes": {k: sha(v) for k, v in files.items()}}
        for key, files, spec in rows
    }
    if len(out) != len(rows):
        raise ValueError("duplicate")
    return out


if __name__ == "__main__":
    d = registry()
    print(len(d), sha(data(d)))
