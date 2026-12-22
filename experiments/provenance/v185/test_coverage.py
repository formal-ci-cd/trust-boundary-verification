"""Check that incomplete scanner evidence is not scored as a clean result."""

import json
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

from compare185 import checked_signals, need, read


def main(root):
    case = min(read((root / "zizmor.json").read_bytes())["runs"])
    codeql = root / "codeql" / case / "default.sarif"
    zizmor = root / "zizmor" / (case + ".sarif")
    need(checked_signals(codeql, "default", case, 17) == [], "baseline")
    need(checked_signals(zizmor, "zizmor", case), "baseline")
    doc = read(codeql.read_bytes())
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "test.sarif"

        def reject(data, reason, suite="default"):
            path.write_text(json.dumps(data))
            try:
                checked_signals(path, suite, case, 17 if suite == "default" else None)
            except ValueError as err:
                need(str(err) == reason, str(err))
                return
            raise ValueError("accepted " + reason)

        broken = deepcopy(doc)
        notes = broken["runs"][0]["invocations"][0]["toolExecutionNotifications"]
        notes.remove(
            next(
                n
                for n in notes
                if n["descriptor"]["id"].endswith("/successfully-extracted-files")
            )
        )
        reject(broken, "CodeQL extraction")
        broken = deepcopy(doc)
        broken["runs"][0]["tool"]["driver"]["rules"][0]["id"] = "different"
        reject(broken, "CodeQL rule IDs")
        broken = deepcopy(doc)
        broken["runs"][0]["invocations"][0]["executionSuccessful"] = False
        reject(broken, "scanner exit")
        broken = read(zizmor.read_bytes())
        loc = broken["runs"][0]["results"][0]["locations"][0]
        loc["physicalLocation"]["artifactLocation"]["uri"] = (
            "other/.github/workflows/reader.yml"
        )
        reject(broken, "zizmor case", "zizmor")
    print("2 original reports accepted, 4 altered reports rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
