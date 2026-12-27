"""Post-hoc structural sensitivity to the archived project slug; never execute a workflow."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v541"))
from audit541 import diff
from compare565 import D, encode, load_units, need, read, score
from measure541 import FLAGS, pairs, reason, roles


def run(b, old, index, source, out):
    units = load_units(index)
    support = read(index / "v2/index.json")
    extra = read(index / "extra/private.json")
    out.mkdir(mode=0o700)
    save = out / "trials"
    save.mkdir()
    (save / "profiles.json").write_bytes(encode({"after": pairs.sha(b)}))
    result = {}
    for arm in ("fixed", "assumptions"):
        rows = []
        for i, u in enumerate(units):
            files = {
                n: (source / "cohort/files" / (h + ".yml"), h)
                for n, h in u["support"].items()
            }
            flags = [*FLAGS]
            if arm == "assumptions":
                if i < 100:
                    flags += ["--step-limit", "256"]
                add = (
                    support.get(str(i), {})
                    if i < 100
                    else extra.get(str(i), {}).get("additional", {})
                )
                for n, h in add.items():
                    need(n not in files, "support")
                    files[n] = (index / ("v2" if i < 100 else "extra") / h, h)
                flags += ["--path-model", "producer", "--assume-upload-input"]
            need(
                re.fullmatch("[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", u["project"])
                and len({Path(n).name.casefold() for n in files}) == len(files),
                "binding",
            )
            scenario = out / f"scenario-{i}.json"
            value = encode({"github_repository": u["project"]})
            if arm == "fixed":
                scenario.write_bytes(value)
            else:
                need(scenario.read_bytes() == value, "constant")
            folder = save / f"{arm}-{i:03d}"
            row = pairs.compile_pair(
                b, folder, u["names"], files, [*flags, "--scenario", str(scenario)]
            )
            if row["status"] == "rejected":
                row["reason"] = reason(folder)
            elif row["status"] == "flat":
                row.update(roles(read(folder / "model.smv.map.json")))
            else:
                raise ValueError(row["status"])
            rows.append(row)
            if (i + 1) % 100 == 0:
                print(arm, i + 1, flush=True)
        (save / (arm + "-private.json")).write_bytes(encode(rows))
        prev = read(old / "trials" / (arm + "-private.json"))
        need(read(old / "trials/profiles.json")["after"] == pairs.sha(b), "build")
        result[arm] = {
            name: diff(prev[s], rows[s])
            for name, s in [
                ("development", slice(0, 100)),
                ("evaluation", slice(100, None)),
            ]
        }
        result[arm]["matched"] = score(old / "relabel", index, save, arm)
    (out / "summary.json").write_bytes(encode(result))
    if (D / "identity.json").exists():
        need(encode(result) == (D / "identity.json").read_bytes(), "same counts")


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:]))
