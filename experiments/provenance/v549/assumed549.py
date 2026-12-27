"""Exploratory post hoc input assumptions only. Never query a third-party model."""

import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v541"))
from audit541 import diff, inspect
from measure541 import FLAGS, check, load_units, pairs, reason, roles, save
from prepare541 import stats


def run(w, source, b, dest):
    units = load_units(w)
    prior = inspect(w, "final402", False)
    base = prior["trials"]
    left = pairs.read(w / "final100/private.json")["trials"]
    extra = pairs.read(w / "extra/private.json")
    support = pairs.read(w / "v2/index.json")
    check(pairs.sha(b) == prior["compiler"], "binary")
    dest.mkdir(mode=0o700)
    observed = []
    for i, u in enumerate(units):
        inputs = {
            n: (source / "cohort/files" / (h + ".yml"), h)
            for n, h in u["support"].items()
        }
        if i < 100:
            base[i] = left[i]
            for n, h in support.get(str(i), {}).items():
                inputs[n] = (w / "v2" / h, h)
        elif str(i) in extra:
            record = extra[str(i)]
            base[i] = record["result"]
            for n, h in record["additional"].items():
                inputs[n] = (w / "extra" / h, h)
        check(len({Path(n).name.casefold() for n in inputs}) == len(inputs), "paths")
        flags = [*FLAGS]
        if i < 100:
            flags += ["--step-limit", "256"]
        flags += ["--path-model", "producer", "--assume-upload-input"]
        p = dest / f"{i:03d}"
        r = pairs.compile_pair(b, p, u["names"], inputs, flags)
        if r["status"] == "rejected":
            r["reason"] = reason(p)
        elif (p / "model.smv.map.json").exists():
            r.update(roles(pairs.read(p / "model.smv.map.json")))
        observed.append(r)
        if (i + 1) % 100 == 0:
            print(i + 1, flush=True)
    save(dest / "private.json", observed)
    save(
        dest / "sensitivity.json",
        {
            "inputs": stats(units)["ordered_digest"],
            "compiler": prior["compiler"],
            "development": diff(base[:100], observed[:100]),
            "evaluation": diff(base[100:], observed[100:]),
        },
    )


if __name__ == "__main__":
    run(*(Path(a).resolve() for a in sys.argv[1:]))
