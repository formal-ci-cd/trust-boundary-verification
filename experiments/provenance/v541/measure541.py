"""Translate fixed inputs and flatten only. Never invoke the workflow or check properties."""

import re
import shutil
import sys
from pathlib import Path

from prepare541 import check, pairs, save, stats

D = Path(__file__).resolve().parent
FLAGS = ["--share-cache-guards", "--share-cache-save-guards"]


def roles(m):
    hits = set()
    unsupported = set()
    for j in m["ir"]["jobs"]:
        side = j["run"]
        for step in j["steps"]:
            for action in step["operations"]:
                kind = action["kind"]
                if kind == ("Upload", "Download")[side]:
                    hits.add(side)
                if kind == "Unsupported" and action["action"].lower().startswith(
                    ("actions/upload-artifact@", "actions/download-artifact@")[side]
                ):
                    unsupported.add(side)
    return {
        "sender": 0 in hits,
        "receiver": 1 in hits,
        "partial": bool(unsupported),
        "diagnostics": sorted({d["code"] for d in m["ir"]["diagnostics"]}),
    }


def reason(p):
    log = (p / "compile.log").read_text(errors="replace")
    for token, label in (
        ("No such file", "missing"),
        ("外部再利用", "external"),
        ("step数", "steps"),
        ("matrix", "matrix"),
        ("runまたはuses", "step_kind"),
        ("未定義", "undefined"),
        ("上限を超え", "limit"),
    ):
        if token in log:
            return label
    return "other"


def load_units(w):
    rows = pairs.read(w / "index/units.json")
    check(stats(rows) == pairs.read(D / "lock.json"), "registration")
    return rows


def run(w, old, b, out, extension):
    rows = load_units(w)
    out.mkdir(mode=0o700)
    support = w / extension if extension else None
    extra = pairs.read(support / "index.json") if support else {}
    trials = []
    for i, unit in enumerate(rows):
        if extension and i >= 100:
            break
        contents = {
            n: (old / "cohort/files" / (h + ".yml"), h)
            for n, h in unit["support"].items()
        }
        for n, h in extra.get(str(i), {}).items():
            check(
                n not in contents
                and re.fullmatch(r"\.github/workflows/[a-zA-Z0-9_.-]+\.ya?ml", n)
                and re.fullmatch(r"[0-9a-f]{64}", h),
                "support path",
            )
            contents[n] = (support / h, h)
        check(
            len(contents) == len({Path(n).name.casefold() for n in contents}),
            "ambiguous support",
        )
        flags = FLAGS + (["--step-limit", "256"] if extension else [])
        p = out / f"{i:03d}"
        item = pairs.compile_pair(b, p, unit["names"], contents, flags)
        if item["status"] == "rejected":
            item["reason"] = reason(p)
        elif (p / "model.smv.map.json").exists():
            m = pairs.read(p / "model.smv.map.json")
            item.update(roles(m))
            check(len({j["run"] for j in m["ir"]["jobs"]}) == 2, "pair")
        trials.append(item)
        if (i + 1) % 50 == 0:
            print(i + 1, flush=True)
    save(
        out / "private.json",
        {
            "compiler": pairs.sha(b),
            "solver": pairs.sha(Path(shutil.which("NuSMV"))),
            "trials": trials,
        },
    )


if __name__ == "__main__":
    run(
        *[Path(a).resolve() for a in sys.argv[1:5]],
        extension=sys.argv[5] if len(sys.argv) > 5 else None,
    )
