"""Recount only the 88 generated archived pairs. No CTL checks, no Action execution."""

import re
import sys
from collections import Counter
from pathlib import Path

from audit542 import D, load, need

sys.path.insert(0, str(D.parent / "v538"))
from archive538 import pairs, save


def roles(folder):
    ir = load(folder / "model.smv.map.json")["ir"]
    out = []
    for run, kind, prefix in (
        (0, "Upload", "actions/upload-artifact@"),
        (1, "Download", "actions/download-artifact@"),
    ):
        ops = [
            (op, s["source"])
            for j in ir["jobs"]
            if j["run"] == run
            for s in j["steps"]
            for op in s["operations"]
        ]
        if any(op["kind"] == kind for op, _ in ops):
            out.append("ok")
            continue
        reasons = set()
        for op, source in ops:
            if op.get("kind") != "Unsupported" or not op.get(
                "action", ""
            ).lower().startswith(prefix):
                continue
            ref = op["action"].split("@")[1]
            codes = {d["code"] for d in ir["diagnostics"] if d.get("source") == source}
            if "action-contract" in codes:
                label = (
                    "legacy"
                    if re.fullmatch("v[123]([.][0-9]+)*", ref) or ref in LEGACY
                    else ("sha" if re.fullmatch("[0-9a-f]{40}", ref) else "tag")
                )
                reasons.add(label)
            else:
                reasons.update(
                    codes
                    & {
                        "workspace-path",
                        "artifact-repository",
                        "artifact-collection-selector",
                        "artifact-run-id",
                        "action-input",
                    }
                )
        need(reasons, (kind, "unexplained omission"))
        out.append("+".join(sorted(reasons)))
    return out


# The recorded release tag table fixes these v2 and v3 references separately.
LEGACY = {
    "3cea5372237819ed00197afe530f5a7ea3e805c8",
    "83fd05a356d7e2593de66fc9913b3002723633cb",
    "f023be2c48cc18debc3bacd34cb396e0295e2869",
    "9782bd6a9848b53b110e712e20e42d89988822b7",
}


def run(default, b, out, mode=None):
    out.mkdir(mode=0o700)
    units = load(default / "private.json")
    need(len(units) == 100, "sample")
    counts = Counter()
    need(mode in (None, "producer"), "mode")
    flags = ["--share-cache-guards", "--share-cache-save-guards"]
    if mode:
        flags += ["--path-model", mode]
    for i, u in enumerate(units):
        if u["results"][1]["status"] == "rejected":
            continue
        p = default / f"{i:03d}-coedit"
        files = {n: (p / Path(n).name, h) for n, h in u["support"].items()}
        paths = []
        for h in u["inputs"]:
            [name] = [n for n, v in u["support"].items() if v == h]
            paths.append(name)
        before = roles(p)
        d = out / f"{i:03d}"
        r = pairs.compile_pair(b, d, paths, files, flags)
        need(r["status"] == "flat" and r["runs"] == 2, "flatten")
        after = roles(d)
        counts["/".join(before + after)] += 1
    save(out / "counts.json", {"compiler": pairs.sha(b), "profiles": counts})


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:4]), *sys.argv[4:])
