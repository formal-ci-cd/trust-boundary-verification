"""Isolated repeat of the interrupted P01 cross-check. Cannot overwrite the original."""
from pathlib import Path
import shutil
import sys
from induction import SMV, decode, read, request, run, save, sha

KEY="P01-frozen"
MODEL="ab503282701f2043d879a8de2d8f0e6b22acecb2818140f74816ff3ae96234a0"
SOLVER="b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
DIGEST="58943bace137120f88b3fb79428255c3f0ef1b6269e77f38ea5eb854301662de"
LIMIT=86400


def retry(prev,out):
    old=prev/KEY
    plan=read(prev/"plan.json")
    r=read(old/"run.json")
    cmd=request(128).replace("-a zigzag ", "-a dual -s forward ")
    if not (plan["coi"] and r["solver"]["rc"]==-9 and r["answers"] is None
            and not r["solver"]["timeout"] and r["id"]==KEY
            and sha(old/"nusmv.log")==r["log_sha"] and r["status"]=="invalid"
            and sha(old/"model.smv")==plan["models"][KEY]==r["model"]==MODEL
            and sha(old/"request.txt")==r["request_sha"]==DIGEST
            and (old/"request.txt").read_text()==plan["request"]==cmd
            and sha(SMV)==plan["solver"]==SOLVER):
        raise ValueError("interrupted trial did not match the logged input")
    out.mkdir()
    save(out/"plan.json",dict(id=KEY,model=MODEL,solver=SOLVER,request_sha=DIGEST,
         limit=LIMIT,prior_failure=r,prior_summary_sha=sha(old/"run.json"),runner=sha(Path(__file__))))
    d=out/KEY
    d.mkdir()
    shutil.copyfile(old/"model.smv",d/"model.smv")
    if sha(d/"model.smv")!=MODEL:
        raise ValueError("copy failed")
    stat=run(d,"nusmv",[SMV,"-coi","-int"],LIMIT,cmd)
    log=d/"nusmv.log"
    a=None if stat["rc"] or stat["timeout"] else decode(log.read_text(errors="replace"),128)
    status=("timeout" if stat["timeout"] else "invalid" if not a else
            "inconclusive" if None in a.values() else "answered")
    save(d/"run.json",dict(id=KEY,model=sha(d/"model.smv"),solver=stat,
         log_sha=sha(log),request_sha=sha(d/"request.txt"),answers=a,status=status))
    print(KEY,status,stat["wall_s"],flush=True)


if __name__=="__main__":
    retry(*(Path(p) for p in sys.argv[1:]))
