"""Proof obligations for inconclusive SAT questions. Never constrain a transition or add a premise."""
from pathlib import Path
import sys
from sensitivity import HERE, PLAN, KEYS, registry, read, require, sha, save
from audit import evidence
from routes import atom
from proofs import extras
from package import archive

A = HERE.parent / "assurance"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def support(cfg):
    if cfg["case"] == "66":
        return [s.replace("q_chosen", "picked") for s in extras("66") if s != "q_chosen"]
    if cfg["policy"] == "current":
        return ["object_1", "event_r0 != " + atom("pull_request_target"),
                "base_branch_r0 != " + atom("main"), "default_branch_r0 != " + atom("main")]
    require(cfg["version"] == "different", cfg)
    return ["version_j1_s4 = version_j3_s6"]


def obligation(source, query, extra):
    return source.read_bytes() + ("\nDEFINE\n  obligation := " +
                                  " | ".join("(" + s + ")" for s in query + extra) + ";\n").encode()


def proposed(root):
    source = root / "sensitivity"
    raw = root / "s1-results-raw"
    idx = read(source / "index.json")
    first = read(raw / "plan.json")
    require(first == dict(index=idx, runner=sha(HERE/"sensitivity.py"), solver=SOLVER, limit=43200), "first plan")
    require(idx["plan"] == PLAN and set(idx["models"]) == set(registry()), "registration")
    terminal = {}
    for key, cfg in registry().items():
        row = idx["models"][key]
        model = source / key / "model.smv"
        require(sha(model) == row["sha256"] and list(row["terms"]) == KEYS, key)
        ans, log, metric = evidence(raw/key, model, KEYS)
        missing = [k for k in KEYS if ans[k] is None]
        terminal[key] = "inconclusive" if missing else "answered"
        yield key, cfg, model, ans, log, metric, missing
    require(terminal == read(raw / "end.json"), "completion")


def prepare(root, dest):
    dest.mkdir()
    plan = {}
    for key, cfg, orig, _, _, _, missing in proposed(root):
        if missing:
            extra = support(cfg)
            p = dest/(key+".smv")
            p.write_bytes(obligation(orig, missing, extra))
            plan[key] = dict(original=sha(orig), query=missing, extra=extra, model=sha(p))
    save(dest/"proofs.json", plan)
    archive(root/(dest.name+".tgz"),
            {**{s:A/s for s in ("launch.sh", "compact.py", "routes.py", "proofs.py")},
             **{"proofs/"+p.name:p for p in dest.iterdir()}})
    print(len(plan), sum(len(v["query"]) for v in plan.values()))


if __name__ == "__main__":
    prepare(*(Path(a) for a in sys.argv[1:]))
