"""Rebuild each query from its pinned input and verify the actual Linux answers."""
import csv
from pathlib import Path
import re
import sys
import tempfile
from compact import HERE, read, require, sha
import routes
import proofs

E = HERE.parents[1]/"public-cases/registry/evaluation"
sys.path.insert(0,str(E))
from boundary import request, decode, induction


def evidence(d, model, keys, algo="zigzag", depth=32):
    row = read(d/"result.json")
    cmd = request(keys,depth)
    if algo=="dual":
        cmd=cmd.replace("-a zigzag ","-a dual -s forward ")
    require(sha(model)==row["model"] and row["solver"]["rc"]==0 and not row["solver"]["timeout"],d)
    require(row["request_sha"]==sha(d/"request.txt") and cmd==(d/"request.txt").read_text(),d)
    require(row["log_sha"]==sha(d/"nusmv.log"),d)
    log=(d/"nusmv.log").read_text()
    ans=decode(log,keys,depth)
    require(ans is not None and ans==row["answers"],d)
    return ans,log,row["solver"]


def states(log, key):
    body=log.split("LEFT_"+key+" ")[1].split("RIGHT_"+key+" ")[0]
    parts=re.split(r"-> (State|Input): (\d+)\.(\d+) <-",body)
    states,inputs=[],[{}]
    for kind, run, step, data in zip(parts[1::4],parts[2::4],parts[3::4],parts[4::4],strict=True):
        require(run==parts[2] and len(inputs)==len(states)+(kind=="State"),key)
        seq=states if kind=="State" else inputs
        require(len(seq)+1==int(step),key)
        seq.append({**(seq[-1] if seq else {}),**dict(re.findall(r"^    (\w+) = (\w+) *$",data,re.M))})
    require(len(states)==len(inputs)>1 and states[0][key]=="FALSE" and states[-1][key]=="TRUE",key)
    return states,inputs


def check_route(log, key, mapping):
    q="q_joint"
    st,inp=states(log,q)
    obj=mapping["objects"][1]
    site,=[s for s in mapping["use_sites"] if s["job"]==3 and s["step"]==7 and s["kind"]=="opaque-may-read"]
    require(obj["job"]==1 and obj["step"]==4 and obj["id"]=="object_1",key)
    saved=next(i for i,x in enumerate(st) if x["object_1"]=="TRUE")
    restored=next(i for i,x in enumerate(st) if x["cache_source_j3_s6"]=="2")
    used=next(i for i,x in enumerate(st) if x[site["privileged_symbol"]]=="TRUE")
    require(0<saved<restored<used==len(st)-1,key)
    require(st[saved-1]["pc_j1"]=="post0" and inp[saved]["actor"]=="2",key)
    require(all(st[saved][x]=="TRUE" for x in ("object_1_untrusted","object_1_member_v_present",
                                              "object_1_member_v_untrusted")),key)
    require(inp[restored]["choice_j3_s6"]=="2" and inp[restored]["actor"]=="4",key)
    require(st[restored-1]["pc_j3"]=="s6" and st[restored]["pc_j3"]=="s7",key)
    file="file_j3_"+routes.atom(obj["path"])
    require(all(st[used-1][file+t]=="TRUE" for t in ("","_shared","_untrusted")),key)
    require(inp[used]["may_read_j3"]=="TRUE" and inp[used]["actor"]=="4",key)
    require(st[used]["outcome_j3_s7"]==routes.atom("success") and st[used]["pc_j1"]=="done",key)
    if key=="61":
        require(st[used]["pr_draft_r0"]=="FALSE",key)
    return "/".join(str(v+1) for v in (saved,restored,used))


def audit(root, dest, temp):
    source=root/"full-context"
    tables=root/"small1"
    global_logs=root/"context1-raw"
    local=root/"route1-raw"
    aux=root/"proofs1-raw"
    idx=read(source/"index.json")
    routes.prepare(tables,temp/"routes")
    proofs.prepare(temp/"routes",local,temp/"proofs")
    route_rows=read(temp/"routes/index.json")
    additional=read(temp/"proofs/proofs.json")
    meta=read(global_logs/"plan.json")
    require(meta["launcher"]==sha(HERE/"recheck.py"),"launcher")
    require(read(local/"plan.json")==dict(index=route_rows,solver=meta["solver"],script=sha(HERE/"routes.py")),"routes")
    require(read(aux/"plan.json")==dict(proofs=additional,solver=meta["solver"],script=sha(HERE/"proofs.py")),"extra")
    rows=[]
    counters=[0,0,0]
    for key in sorted(idx):
        g,log,metric=evidence(global_logs/(key+".sat"),source/key/"model.smv",induction.KEYS)
        require(None not in g.values() and meta["models"][key+".sat"]==idx[key]["model"]==sha(source/key/"model.smv"),key)
        mapping=read(source/key/"model.smv.map.json")
        sites=[]
        if g[induction.KEYS[1]]:
            st,_=states(log,induction.KEYS[1])
            sites=[f'j{s["job"]}s{s["step"]}' for s in mapping["use_sites"] if st[-1][s["privileged_symbol"]]=="TRUE"]
            require(sites,key)
        row=dict(case=key,variant=idx[key]["variant"],objects=len(mapping["objects"]),
                 explicit=g[induction.KEYS[0]],possible=g[induction.KEYS[1]],sample_sites="|".join(sites) or "NA",
                 global_s=metric["wall_s"],global_peak_kib=metric["wait4_maxrss_kib"])
        if key in route_rows:
            q=list(route_rows[key]["queries"])
            answers,log,metric=evidence(local/key,temp/"routes"/(key+".smv"),q)
            missing=[k for k,v in answers.items() if v is None]
            counters[0]+=len(q)
            counters[1]+=len(missing)
            if missing:
                require(additional[key]["query"]==missing,key)
                for algo in ("zigzag","dual"):
                    more,_,_=evidence(aux/(key+"."+algo), temp/"proofs"/(key+".smv"),["obligation"],algo,4)
                    require(more=={"obligation":False},key)
                answers.update(dict.fromkeys(missing,False))
            row.update(answers)
            row.update(steps=check_route(log,key,mapping) if answers["q_joint"] else "NA",
                       proved_extra="|".join(missing) or "none",route_s=metric["wall_s"],
                       route_peak_kib=metric["wait4_maxrss_kib"])
            counters[2]+=int(answers["q_joint"])
        rows.append(row)
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with dest.open("x") as f:
        w=csv.DictWriter(f,keys,restval="NA",lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("global",len(rows)*2,"scoped/strengthened/joint",counters)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        audit(Path(sys.argv[1]),Path(sys.argv[2]),Path(d))
