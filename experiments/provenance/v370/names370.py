"""Exploratory extension. Probe a literal name whose service behavior is out of scope."""

import sys
from pathlib import Path

from review370 import encode, upload, wait


def names():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v347"))
    from reference347 import inputs

    base = inputs("RR-00-10")
    source = base["source.yml"].decode().split("      - parallel:\n")[0]
    data = {}
    for schedule in ("mixed", "serial"):
        bg = schedule == "mixed"
        for role, target, helper in (
            ("plain", "note-part", "other-part"),
            ("target", "note/part", "other-part"),
            ("aux", "note-part", "other/part"),
        ):
            sender = source + upload(1, target, bg=bg) + upload(2, helper, bg=False)
            if bg:
                sender += wait("all", 2)
            data[f"names-{schedule}-{role}"] = {
                "source.yml": sender,
                "reader.yml": base["reader.yml"]
                .decode()
                .replace("name: report", "name: " + target),
                "settings.json": base["settings.json"].decode(),
                "questions": {
                    "both_saved": "object_0 & object_1 & boundary_outcome_end",
                    "joint_write": "object_0 & pr_artifact_boundary & boundary_outcome_end",
                },
            }
    return data


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(names()))
