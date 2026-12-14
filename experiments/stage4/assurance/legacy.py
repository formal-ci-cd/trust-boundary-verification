"""Compare the frozen two-workflow results to the archived Rust evaluation."""
import csv
from pathlib import Path
import sys
from compact import read, require, sha, HERE


def verify(folder):
    tables = HERE.parent/"october/tables"
    tan=read(folder/"tan/models.json")
    totals={}
    for label,n,q in [("matrix",68,476), ("artifact",214,214), ("tanstack",10,48)]:
        reference=list(csv.DictReader((tables/(label+".csv")).open()))
        require(len(reference)==n,label)
        count=0
        for row in reference:
            key=row.get("id",row.get("case"))
            if label=="tanstack":
                d=folder/"tan/models"/key
                info=tan[key]
                tests=info["answers"] or {}
            else:
                d=folder/"rust"/key
                info=read(d/"result.json")
                require(info["answers"] and info["rc"]==0 and sha(d/"nusmv.log")==info["log_sha"],key)
                tests=info["answers"]
                if label=="artifact":
                    tests={"reachable":tests[row["predicate"]]}
                else:
                    require(tests==info["previous"],key)
            require(sha(d/"model.smv")==info["model"]==row["model"],key)
            require(all(isinstance(v,bool) and row[k]==str(v) for k,v in tests.items()),key)
            count+=len(tests)
        require(count==q,label)
        totals[label]=count
    print(totals)


if __name__=="__main__":
    verify(Path(sys.argv[1]))
