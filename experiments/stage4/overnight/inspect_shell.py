"""Independently bind Linux CTL output to inputs, unmodified model bodies and the two-bit file-store oracle."""
from collections import Counter
import csv
import hashlib
from pathlib import Path
import re
import sys
from compact import require, sha, read
from matrix import commands, decode
from shell_checks import grid, additions, PIN
from strength import SOLVER

TAG = re.compile(rb"^  next\(direct_file_j1_\w+\) := case\n(?:    [^\n]+\n)+  esac;\n", re.M)


def audit(folder, cases):
    require(read(folder/"end.json") == {"answered":len(cases)}, folder)
    meta = read(folder/"meta.json")
    require(meta["predictions"] == PIN and meta["solver"] == SOLVER and meta["limit"] == 43200
            and meta["script"] == sha(Path(__file__).with_name("shell_checks.py")), folder)
    require({d.name for d in folder.iterdir() if d.is_dir()} == {f'{r["index"]:04}' for r in cases}, folder)
    for case in cases:
        d = folder/f'{case["index"]:04}'
        r = read(d/"result.json")
        require(r["index"]==case["index"] and r["status"]=="answered" and r["rc"]==0, d)
        files = {"mapping":"model.smv.map.json", "request":"request.txt", "model":"model.smv", "log":"nusmv.log"}
        require(all(sha(d/v)==r[k] for k,v in files.items()), d)
        require(all(sha(d/k)==v for k,v in case["inputs"].items()), d)
        extra, syms = additions(read(d/files["mapping"]))
        body = (d/files["model"]).read_bytes()
        require(body.endswith(extra) and hashlib.sha256(body[:-len(extra)]).hexdigest()==r["original"], d)
        require((d/files["request"]).read_text() == commands(syms), d)
        ans = decode((d/files["log"]).read_text(), syms)
        require(ans==r["answers"] and ans.keys()==case["expected"].keys(), d)
        for bit in (0,1):
            require(ans[f"q_{bit}_success"] or ans[f"q_{bit}_failure"], d)
        body_without_tags, n = TAG.subn(b"", body)
        require(n==2, d)
        yield dict(answers=ans, fingerprint=hashlib.sha256(body_without_tags).hexdigest(),
                   model=r["original"], log=r["log"])


def compare(root, dest):
    cases = grid(root/"shell.json")
    folders = [root/f"sh{i}-raw" for i in (0,1)]
    iters = [audit(d,cases) for d in folders]
    summary, defects, delta = Counter(), [Counter(),Counter()], Counter()
    rows = []
    for row, first, second in zip(cases,*iters,strict=True):
        require(first["fingerprint"]==second["fingerprint"],row["index"])
        summary["models"] += 1
        summary["model_changed"] += first["model"] != second["model"]
        summary["queries"] += len(row["expected"])
        errors = []
        for i, result in enumerate([first,second]):
            wrong = sorted(k for k,v in result["answers"].items() if v!=row["expected"][k])
            defects[i].update(wrong)
            summary[f"wrong_models_{i}"] += bool(wrong)
            summary[f"wrong_cells_{i}"] += len(wrong)
            errors.append("|".join(wrong))
        for k,v in first["answers"].items():
            if v != second["answers"][k]:
                delta[(k,v)] += 1
        rows.append(dict(id=row["index"], sequence=" ".join(row["sequence"]), before=errors[0], after=errors[1],
                         base_log=first["log"],patched_log=second["log"]))
    with dest.open("x",newline="") as f:
        writer=csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(dict(summary))
    print("wrong", [dict(item) for item in defects])
    print("changed from", dict(delta))


if __name__=="__main__":
    compare(*(Path(p) for p in sys.argv[1:]))
