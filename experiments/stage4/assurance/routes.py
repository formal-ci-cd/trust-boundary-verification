"""Seven workflow replay: the selected Cache object, not a hit elsewhere in the run."""
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import re
import sys

from compact import read, require, sha


def atom(s):
    return "v" + s.encode().hex()


def queries(m, case):
    jobs = m["ir"]["jobs"]
    p, = [i for i,j in enumerate(jobs) if j["run"] == 0 and j["id"] == "benchmark-pr"]
    c, = [i for i,j in enumerate(jobs) if j["run"] == 1 and j["id"] == "release"]
    src, = [o for o in m["objects"] if o["job"] == p]
    dst, = [o for o in m["objects"] if o["job"] == c]
    require(src["cache"] and dst["cache"] and src["post"] and dst["post"],case)
    require(src["path"] == dst["path"] and src["name"] == dst["name"],case)
    member, = [t for t in m["members"] if t["object"]==src["id"]]
    require(member["relative_path"]=="", case)
    slot = m["objects"].index(src)+1
    producer_step, step = src["step"], dst["step"]
    use, = [s for s in m["use_sites"] if s["job"] == c and s["step"] == step+1 and s["kind"] == "opaque-may-read"]
    require(jobs[c]["steps"][step+1]["operations"] == [{"kind":"Opaque","script":"pnpm install --frozen-lockfile"}],case)
    require(use["source"].endswith(".runs.steps[4]"),case)
    tag = f"cache_source_j{c}_s{step}"
    selected = f"{tag} = {slot}"
    ok = atom("success")
    ready = f"outcome_j{c}_s{step} = {ok} & outcome_j{c}_s{step+1} = {ok}"
    source = f"file_j{p}_" + atom(src["path"])
    target = f"file_j{c}_" + atom(dst["path"])
    untrusted = f'{src["id"]} & {src["id"]}_untrusted & {member["presence"]} & {member["origin"]}'
    delivered = f"pc_j{c} = s{step+1} & {selected} & {target} & {target}_shared & {target}_untrusted"
    use_step = f"pc_j{c} = s{step+2} & {ready} & {use['privileged_symbol']}"
    joint = f"{untrusted} & {selected} & {use_step} & pc_j{p} = done & {source} & {source}_untrusted"
    # In the October controls step 12 is the original simulated terminal condition.
    require(jobs[c]["steps"][12]["source"].endswith(".steps[8]"),case)
    end = f"{untrusted} & {selected} & {ready} & {use['privileged_symbol']} & outcome_j{c}_s12 = {ok}"
    q = dict(producer=f"outcome_j{p}_s{producer_step} = {ok}", reader=ready,
             saved=untrusted, chosen=selected, placed=delivered, joint=joint, later=end)
    if case == "61":
        q.update(draft_joint=f"pr_draft_r0 & {joint}", draft_live=f"pr_draft_r0 & {ready}",
                 ready_joint=f"!pr_draft_r0 & {joint}")
    return {"q_"+k:v for k,v in q.items()}


def prepare(folder, out):
    out.mkdir()
    rows = list(csv.DictReader((folder/"compact.csv").open()))
    require(len(rows)==11, "expected 11 cases")
    index = {}
    for r in rows:
        case = r["case"]
        model = folder/case/"trace.smv"
        m = read(folder/case/"trace.smv.map.json")
        require(sha(model)==r["trace_sha256"],case)
        if case == "68":
            require(not m["objects"],case)
            continue
        q = queries(m,case)
        text=model.read_text()
        require(not re.search(r"^\s*(?:FAIRNESS|COMPASSION|JUSTICE)\b",text,re.M),case)
        text += "\nDEFINE\n" + "".join(f"  {k} := {v};\n" for k,v in q.items())
        p=out/(case+".smv")
        p.write_text(text)
        index[case]=dict(sha256=sha(p),queries=q)
    import json
    (out/"index.json").write_text(json.dumps(index,indent=2)+"\n")


def launch(folder,out):
    from recheck import trial
    from xeon import save, SMV
    index=read(folder/"index.json")
    require(len(index)==10,"case set")
    out.mkdir()
    for key,row in index.items():
        require(sha(folder/(key+".smv"))==row["sha256"],key)
    save(out/"plan.json",dict(index=index,solver=sha(SMV),script=sha(Path(__file__))))
    def one(key):
        return trial(key,folder/(key+".smv"),out,"sat",list(index[key]["queries"]))
    with ThreadPoolExecutor(max_workers=len(index)) as pool:
        save(out/"end.json",dict(pool.map(one,sorted(index))))


if __name__=="__main__":
    {"prepare":prepare,"launch":launch}[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
