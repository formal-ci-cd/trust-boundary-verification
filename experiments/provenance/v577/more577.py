"""Additional literal inputs, kept separate from both historical populations."""

import json
from itertools import product

from frontend577 import DOWN, UP


def extra(parallel, serial):
    for knobs in product((False, True), repeat=5):
        right, grant, force, always, tolerate = knobs
        files = parallel.copy()
        parts = files["source.yml"].decode().split("    runs-on: ubuntu-latest\n")
        parts[1 + int(right)] = (
            "    permissions: {contents: write}\n" + parts[1 + int(right)]
        )
        src = "    runs-on: ubuntu-latest\n".join(parts)
        if tolerate:
            src = src.replace(
                "        with:", "        continue-on-error: true\n        with:"
            )
        files["source.yml"] = src.encode()
        reader = files["reader.yml"].replace(b"contents: read", b"contents: write")
        if always:
            reader = reader.replace(
                b"github.event.workflow_run.conclusion == 'success'", b"true"
            )
        files["reader.yml"] = reader
        s = json.loads(files["settings.json"])
        s.update(send_write_tokens=grant, assume_overwrite_delete=force)
        files["settings.json"] = json.dumps(s, sort_keys=True).encode()
        yield "new-race-" + "".join(str(int(x)) for x in knobs), files
    for knobs in product((False, True), repeat=5):
        renamed, force, skip, reverse, allow = knobs
        files = serial.copy()
        name = "second" if renamed else "note"
        src = files["source.yml"].decode()
        src += f"""      - run: echo gamma > note.txt
      - uses: {UP}
        if: {str(not skip).lower()}
        with: {{name: {name}, overwrite: true, path: note.txt}}
"""
        files["source.yml"] = src.encode()
        template = files["reader.yml"].decode().split("    steps:")[0]
        template = template.replace(
            "github.event.workflow_run.conclusion == 'success'", "true"
        )
        wants = ["note", name]
        if reverse:
            wants.reverse()
        steps = ""
        for k, art in enumerate(wants):
            steps += f"""      - uses: {DOWN}
        continue-on-error: {str(allow).lower()}
        with:
          name: {art}
          path: dest{k}
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
        files["reader.yml"] = (template + "    steps:\n" + steps).encode()
        s = json.loads(files["settings.json"])
        s.update(assume_overwrite_delete=force)
        files["settings.json"] = json.dumps(s, sort_keys=True).encode()
        # Swapping two identical demands is not a second experiment.
        if renamed or not reverse:
            yield "new-third-" + "".join(str(int(x)) for x in knobs), files
