"""Finish the 2x2 method grid at fixed depth. Do not rerun the existing four cells."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
from sensitivity import HERE, require, read, save, sha
from deep import SELECTED, KEYS, DEPTH, LIMIT

OPTIONS = {"full-zigzag":False, "coi-zigzag":True, "full-dual":False}


def settings(option):
    from boundary import request
    cmd = request(KEYS,DEPTH)
    if option.endswith("-dual"):
        cmd = cmd.replace("-a zigzag ","-a dual -s forward ")
    return (["-coi","-int"] if OPTIONS[option] else ["-int"]), cmd


def pack(root,dest):
    from package import archive
    source = root/"sensitivity"
    idx = read(source/"index.json")
    files = {p:HERE/p for p in ("deep.py","paired_depth.py","paired-depth.md","conditions.py","sensitivity.py")}
    files["prepared/index.json"] = source/"index.json"
    for k in SELECTED:
        p = source/k/"model.smv"
        require(sha(p)==idx["models"][k]["sha256"],k)
        files["prepared/"+k+".smv"] = p
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)/"launch.sh"
        p.write_text((HERE/"launch.sh").read_text().replace("sensitivity.py launch","paired_depth.py launch"))
        archive(dest,{**files,"launch.sh":p})


def launch(source, out):
    from xeon import SMV,run
    from boundary import decode
    table = read(source/"index.json")
    models = {k:table["models"][k]["sha256"] for k in SELECTED}
    out.mkdir()
    save(out/"plan.json",dict(script=sha(Path(__file__)),design=sha(HERE/"paired-depth.md"),solver=sha(SMV),
                             limit=LIMIT,models=models,settings={k:list(settings(k)) for k in OPTIONS}))
    def one(item):
        key, option = item
        d = out/(key+"."+option)
        d.mkdir()
        p = d/"model.smv"
        p.write_bytes((source/(key+".smv")).read_bytes())
        require(sha(p)==models[key],d)
        args, cmd = settings(option)
        stat = run(d,"nusmv",[SMV,*args],LIMIT,cmd)
        log = d/"nusmv.log"
        ans = None if stat["timeout"] or stat["rc"] else decode(log.read_text(errors="replace"),KEYS,DEPTH)
        status = ("timeout" if stat["timeout"] else "invalid" if ans is None else
                  "inconclusive" if None in ans.values() else "answered")
        save(d/"result.json", dict(model=sha(p),request_sha=sha(d/"request.txt"),log_sha=sha(log),
                                   status=status,answers=ans,solver=stat))
        print(d.name,status,stat["wall_s"],flush=True)
        return d.name,status
    work = [(k,option) for k in SELECTED for option in OPTIONS]
    with ThreadPoolExecutor(max_workers=len(work)) as pool:
        save(out/"end.json",dict(pool.map(one,work)))


if __name__=="__main__":
    {"pack":pack,"launch":launch}[sys.argv[1]](*(Path(p) for p in sys.argv[2:]))
