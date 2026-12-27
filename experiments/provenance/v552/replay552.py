"""Final, explicitly post-hoc structural replay. Never run project workflows or query reachability on them."""

import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v541"))
from audit541 import diff, inspect
from measure541 import FLAGS, check, load_units, pairs, reason, roles, save


def run(w, src, b, out):
    data = load_units(w)
    first = inspect(w, "final402", False)
    extended = inspect(w, "final100", True)
    support = pairs.read(w / "v2/index.json")
    extra = pairs.read(w / "extra/private.json")
    old = first["trials"]
    middle = extended["trials"] + [
        extra[str(i)]["result"] if str(i) in extra else old[i] for i in range(100, 402)
    ]
    assumed = pairs.read(w / "assumed2/private.json")
    out.mkdir(mode=0o700)
    result = {"before": first["compiler"], "after": pairs.sha(b)}
    fixed = []
    for name, prev in [
        ("fixed", old),
        ("supplement", middle),
        ("assumptions", assumed),
    ]:
        rows = []
        for i, u in enumerate(data):
            files = {
                n: (src / "cohort/files" / (h + ".yml"), h)
                for n, h in u["support"].items()
            }
            flags = [*FLAGS]
            if name != "fixed":
                if i < 100:
                    flags += ["--step-limit", "256"]
                added = (
                    support.get(str(i), {})
                    if i < 100
                    else extra.get(str(i), {}).get("additional", {})
                )
                for n, h in added.items():
                    check(n not in files, "support")
                    files[n] = (w / ("v2" if i < 100 else "extra") / h, h)
                if name == "assumptions":
                    flags += ["--path-model", "producer", "--assume-upload-input"]
                if name == "supplement" and not added and i >= 100:
                    rows.append(fixed[i])
                    continue
            check(len({Path(p).name.casefold() for p in files}) == len(files), "paths")
            dest = out / f"{name}-{i:03d}"
            r = pairs.compile_pair(b, dest, u["names"], files, flags)
            if r["status"] == "rejected":
                r["reason"] = reason(dest)
            elif (dest / "model.smv.map.json").exists():
                m = pairs.read(dest / "model.smv.map.json")
                check({j["run"] for j in m["ir"]["jobs"]} == {0, 1}, "runs")
                r.update(roles(m))
            rows.append(r)
            if (i + 1) % 100 == 0:
                print(name, i + 1, flush=True)
        if name == "fixed":
            fixed = rows
        save(out / (name + "-private.json"), rows)
        result[name] = {
            "development": diff(prev[:100], rows[:100]),
            "evaluation": diff(prev[100:], rows[100:]),
        }
        print(
            name,
            [
                (r["after"]["flat"], r["after"]["both"], r["both_gain"], r["both_loss"])
                for r in result[name].values()
            ],
            flush=True,
        )
    save(out / "profiles.json", result)


if __name__ == "__main__":
    run(*(Path(a).resolve() for a in sys.argv[1:]))
