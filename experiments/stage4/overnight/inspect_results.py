"""Reconstruct the change to each formula, verify paired induction and replay positive route witnesses."""
import csv
import sys
from pathlib import Path
from strength import A, SOLVER, proposed, obligation, support
from sensitivity import read, sha, require, KEYS
from audit import evidence, states
from routes import atom


def route(log, model, projected=False):
    key = "read_with_contents"
    st, inp = states(log, key)
    mapping = read(model.parent/"base.smv.map.json")
    site, = [s for s in mapping["use_sites"] if s["job"] == 3 and s["step"] == 7 and s["kind"] == "opaque-may-read"]
    obj = mapping["objects"][1]
    require((obj["job"], obj["step"], obj["id"]) == (1, 4, "object_1"), model)
    file = "file_j3_" + atom(obj["path"])
    save = next(i for i,x in enumerate(st) if x["object_1"] == "TRUE")
    restore = next(i for i,x in enumerate(st) if x["cache_source_j3_s6"] == "2")
    use = next(i for i,x in enumerate(st) if x[site["scoped_write"]["contents"]] == "TRUE")
    require(0 < save < restore < use == len(st)-1, model)
    require(st[save-1]["pc_j1"] == "post0" and inp[save]["actor"] == "2", model)
    require(all(st[i][v] == "TRUE" for i in range(save,use+1)
                for v in ("object_1", "object_1_member_v_present", "object_1_member_v_untrusted",
                          "object_1_untrusted")), model)
    require(st[restore-1]["pc_j3"] == "s6" and st[restore]["pc_j3"] == "s7", model)
    require(inp[restore]["choice_j3_s6"] == "2" and inp[restore]["actor"] == "4", model)
    require(all(st[i][file+t] == "TRUE" for i in range(restore,use)
                for t in ("","_shared","_untrusted")), model)
    require(st[use-1]["pc_j3"] == "s7" and inp[use]["actor"] == "4" and inp[use]["may_read_j3"] == "TRUE", model)
    require(st[use]["pc_j3"] == "s8" and st[use]["pc_j1"] == "done", model)
    require(st[use][site["privileged_symbol"]] == "TRUE", model)
    # The original query has no producer-step outcome literal. COI can omit that
    # observation. Do not reconstruct it from the later post save.
    if not projected or "outcome_j1_s4" in st[use]:
        require(st[use]["outcome_j1_s4"] == atom("success"), model)
    require(all(st[use][s] == atom("success") for s in ("outcome_j3_s6","outcome_j3_s7")), model)
    require(all(x["version_j1_s4"] == x["version_j3_s6"] for x in st), model)
    return "/".join(str(i+1) for i in (save,restore,use))


def inspect(root, dest):
    proof = root/"proof1"
    raw = root/"proof1-results-raw"
    plan = read(proof/"proofs.json")
    require(read(raw/"plan.json") == dict(proofs=plan, solver=SOLVER, script=sha(A/"proofs.py")), "proof plan")
    rows, used, terminal = [], set(), {}
    for k, cfg, model, answer, log, metric, missing in proposed(root):
        times = {}
        if missing:
            used.add(k)
            aux = support(cfg)
            p = proof/(k+".smv")
            require(p.read_bytes() == obligation(model,missing,aux), k)
            require(plan[k] == dict(original=sha(model),query=missing,extra=aux,model=sha(p)), k)
            for algo in ("zigzag", "dual"):
                label = k+"."+algo
                result, _, stats = evidence(raw/label,p,["obligation"],algo,4)
                require(result == {"obligation":False} and read(raw/label/"result.json")["status"] == "proved", label)
                terminal[label] = "proved"
                times[algo] = stats["wall_s"]
        final = {key:False if key in missing else answer[key] for key in KEYS}
        witness = route(log,model) if final["read_with_contents"] else ""
        rows.append(dict(condition=k, **final, first_unresolved="|".join(missing),
                         matched=sum(final[q] == cfg["expected"][q] for q in KEYS),
                         save_restore_use=witness, initial_s=metric["wall_s"],
                         peak_kib=metric["wait4_maxrss_kib"], zigzag_s=times.get("zigzag",""),
                         dual_s=times.get("dual",""), model=sha(model), log=sha(root/"s1-results-raw"/k/"nusmv.log")))
    require(set(plan) == used and read(raw/"end.json") == terminal, "coverage")
    with dest.open("x",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("models", len(rows), "matched", sum(r["matched"] for r in rows), "paired proofs", len(used))
    print({k:sum(r[k] for r in rows) for k in KEYS})


if __name__ == "__main__":
    inspect(*(Path(p) for p in sys.argv[1:]))
