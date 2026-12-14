"""Fixed-packet ref provenance controls. Use matched windows and an identical base transition model."""
import csv
from pathlib import Path
import re
import shutil
import subprocess
import sys
from compact import HERE, read, require, sha

sys.path.insert(0,str(HERE.parents[1]/"public-cases/registry/evaluation"))
from boundary import SMV, packet, solve, request, decode

ADDED=re.compile(rb"^(?:  checkout_(?:ok|metadata)_j\d+_s\d+ := [^\n]+;|CTLSPEC NAME no_checkout_(?:ok|metadata)_j\d+_s\d+ := [^\n]+;)\n",re.M)


def evaluate(binary, inputs, out):
    out.mkdir()
    cases=packet(inputs)
    pins={r["id"]+"."+r["mode"]:r["model_sha256"] for r in
          csv.DictReader((HERE.parents[1]/"public-cases/registry/evaluation/boundary-results.csv").open())}
    output=[]
    for version in ["before","after"]:
        k="attest-"+version
        for grant in [False,True]:
            ident=k+(".direct-read" if grant else ".direct-base")
            d=out/ident
            d.mkdir()
            args=[]
            for file in cases[k]:
                shutil.copyfile(file,d/file.stem)
                args.append("./"+file.stem)
            args+=["--trace-artifact-origins","--no-job-limit","--repository-visibility","public","--send-write-tokens","false"]
            if grant:
                (d/"scenario.json").write_text('{"artifact_assumptions":[{"kind":"upstream_read","job":1,"step":0,"name":"rebuilt-dist"}]}\n')
                args+=["--scenario","scenario.json"]
            with (d/"compile.log").open("xb") as log:
                for tag,more in (("base",[]),("model",["--trace-checkout-inputs"])):
                    subprocess.run([binary,"compile",*args,*more,"--output",tag+".smv"],cwd=d,
                                   stdout=log,stderr=log,check=True)
            require(sha(d/"base.smv")==pins[ident],ident)
            text=ADDED.sub(b"",(d/"model.smv").read_bytes())
            require(text==(d/"base.smv").read_bytes(),ident+" transition change")
            m=read(d/"model.smv.map.json")
            info,=[x for x in m["checkout_inputs"] if x["job"]==1 and x["step"]==2]
            live=info["succeeded"]
            pair=info["joint_candidate"]
            keys=[live,"untrusted_transfer"]+([pair] if pair else [])
            a=solve(d,"zigzag",request(keys),lambda raw:decode(raw,keys))
            b=solve(d,"dual",request(keys).replace("-a zigzag ","-a dual -s forward "),lambda raw:decode(raw,keys))
            require(a and a==b and None not in a.values(),(ident,a,b))
            output.append(dict(id=ident,source=info["ref_source"],key=info["output_key"] or "NA",
                               transferred=a["untrusted_transfer"],consumer=a[live],
                               joint=a[pair] if pair else "NA",model=sha(d/"model.smv")))
    with (out/"metadata.csv").open("x") as f:
        w=csv.DictWriter(f,output[0],lineterminator="\n")
        w.writeheader()
        w.writerows(output)


if __name__=="__main__":
    evaluate(*(Path(p).resolve() for p in sys.argv[1:]))
