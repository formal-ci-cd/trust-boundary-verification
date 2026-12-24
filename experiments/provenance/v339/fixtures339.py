"""Predeclare inert one-run controls and a stable site ledger before expansion."""

import json
from hashlib import sha256

U = "actions/upload-artifact@v7"
D = "actions/download-artifact@v8"
UNSUPPORTED = "actions/upload-artifact@v1"
C = "lab/fixture@v1"


def data(v):
    return (json.dumps(v, sort_keys=True, indent=2) + "\n").encode()


def digest(v):
    return sha256(v).hexdigest()


def upload(name="report", path="note.txt", action=U):
    return {"uses": action, "with": {"name": name, "path": path}}


def pick(key="label", value="report", on=True):
    return {"id": "pick", "if": on, "run": f'echo "{key}={value}" >> "$GITHUB_OUTPUT"'}


def generate(
    k,
    bits,
    *,
    request="report",
    composite=None,
    second=None,
    label=None,
    path=None,
    raw=None,
    matrix=None,
    save=None,
    delivery=None,
    success=None,
):
    steps = [{"run": "echo demo > note.txt"}]
    work = {"runs-on": "ubuntu-latest", "steps": steps}
    source = {"on": "push", "jobs": {"example": work}}
    settings = {
        "operation_outcome": True,
        "disable_cancel_input": True,
        "require_artifact_selection": True,
        "cache_inventory_complete": True,
        "trace_object_receipts": True,
        "trace_member_receipts": True,
    }
    files = {}
    spec = upload()
    positions = {}
    if label:
        steps.append(pick(on=label == "issued"))
        spec["with"]["name"] = "${{ steps.pick.outputs.label }}"
    if path:
        steps.append(
            pick("file", "note.txt")
            if path == "issued"
            else {"id": "pick", "run": "echo done"}
        )
        spec["with"]["path"] = "${{ steps.pick.outputs.file }}"
    if raw:
        spec["with"]["archive"] = False
        if raw == "typed":
            settings["upload_file_roots"] = [
                {"job": 0, "step": 1, "path": "/workspace/note.txt"}
            ]
    if k == "contract":
        spec["uses"] = UNSUPPORTED
    if matrix:
        report = """echo 'labels=["report"]' >> "$GITHUB_OUTPUT" """
        other = """echo 'labels=["other"]' >> "$GITHUB_OUTPUT" """
        script = {"constant": report, "opaque": "python generate.py"}.get(
            matrix,
            f"""if [ "$MODE" = 'primary' ]; then
  {report}
else
  {other}
fi""",
        )
        source["jobs"]["prepare"] = {
            "runs-on": "ubuntu-latest",
            "steps": [
                {
                    "id": "make",
                    "env": {"MODE": "alternate" if matrix == "other" else "primary"},
                    "run": script,
                }
            ],
            "outputs": {"labels": "${{ steps.make.outputs.labels }}"},
        }
        work.update(
            needs="prepare",
            strategy={
                "matrix": {"label": "${{ fromJSON(needs.prepare.outputs.labels) }}"}
            },
        )
        spec["with"]["name"] = "${{ matrix.label }}"
    args = []
    if composite:
        steps.append({"uses": C})
        inner = [spec]
        if composite == "output":
            spec["with"]["name"] = "${{ steps.pick.outputs.label }}"
            inner.insert(0, {**pick(), "shell": "bash"})
            inner[0].pop("if")
        body = data(
            {
                "name": "Synthetic wrapper",
                "description": "One upload",
                "runs": {"using": "composite", "steps": inner},
            }
        )
        positions["primary"] = (
            f"steps[1] -> {C}#{digest(body)}.runs.steps[{len(inner) - 1}]"
        )
        if composite != "missing":
            files["fixture.yml"] = body
            files["actions.json"] = data(
                {C: {"path": "fixture.yml", "sha256": digest(body)}}
            )
            args = ["--composite-sources", "actions.json"]
    else:
        positions["primary"] = f"steps[{len(steps)}]"
        steps.append(spec)
    if second:
        positions["second"] = f"steps[{len(steps)}]"
        steps.append(
            upload(name="extra", action=U if second == "supported" else UNSUPPORTED)
        )
    positions["receive"] = f"steps[{len(steps)}]"
    steps.append({"uses": D, "with": {"name": request, "path": "inbox"}})
    files.update({"source.yml": data(source), "settings.json": data(settings)})
    return (
        k,
        files,
        {
            "sites": positions,
            "args": args,
            "expected": {
                "positions": bits,
                "saved": save,
                "delivered": delivery,
                "download_succeeded": success,
            },
        },
    )


def cases():
    yes = {"save": ["report"], "delivery": ["report"], "success": True}
    yield generate("base", "11", **yes)
    for mode in ("missing", "static", "output"):
        allowed = mode != "missing"
        yield generate(
            "wrap-" + mode,
            "11" if allowed else "01",
            composite=mode,
            **(yes if allowed else {}),
        )
    yield generate("contract", "01")
    yield generate("raw-untyped", "01", raw="untyped")
    yield generate(
        "raw-wrong-name", "11", raw="typed", save=["note.txt"], success=False
    )
    yield generate(
        "raw-file-name",
        "11",
        raw="typed",
        request="note.txt",
        save=["note.txt"],
        delivery=["note.txt"],
        success=True,
    )
    yield generate("name-issued", "11", label="issued", **yes)
    yield generate(
        "name-skipped", "11", label="skipped", save=[], delivery=[], success=False
    )
    yield generate("path-issued", "11", path="issued", **yes)
    yield generate("path-unknown", "01", path="unknown")
    yield generate("grid-constant", "11", matrix="constant", **yes)
    yield generate("grid-report", "11", matrix="report", **yes)
    yield generate(
        "grid-other", "11", matrix="other", save=["other"], delivery=[], success=False
    )
    yield generate("grid-opaque", "reject", matrix="opaque")
    for supplied in (False, True):
        for supported in (False, True):
            bits = f"{int(supplied)}{int(supported)}1"
            expected = {**yes, "save": ["extra", "report"]} if bits == "111" else {}
            yield generate(
                "cross-" + bits,
                bits,
                composite="static" if supplied else "missing",
                second="supported" if supported else "unsupported",
                **expected,
            )


def registry():
    rows = {}
    for k, f, v in cases():
        if k in rows:
            raise ValueError(k)
        rows[k] = {**v, "files": {n: digest(b) for n, b in f.items()}}
    return rows


if __name__ == "__main__":
    r = registry()
    print(
        "inputs",
        len(r),
        "root bytes",
        len({x["files"]["source.yml"] for x in r.values()}),
        "planned positions",
        sum(len(v["sites"]) for v in r.values()),
        digest(data(r)),
    )
