"""Read-only snapshot: a progress marker is not a proof. Use on the experiment host."""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys


def snapshot(batches):
    result = {"utc": datetime.now(timezone.utc).isoformat(), "batches":{}}
    for batch in batches:
        root = Path(batch)/"data/run"
        if not root.is_dir() or Path(batch).name != batch:
            raise ValueError(batch)
        proc = subprocess.run(["docker","inspect","-f","{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}",
                               "tbv-run01-"+batch],capture_output=True,check=True,text=True)
        records = {}
        for d in sorted(root.iterdir()):
            if not d.is_dir():
                continue
            final = next((p for p in (d/"result.json",d/"run.json") if p.is_file()),None)
            if final:
                rec = json.loads(final.read_text())
                solver = rec.get("solver",{})
                records[d.name] = dict(last=rec.get("status","recorded"), recorded=True,
                                       seconds=solver.get("wall_s"), peak_kib=solver.get("wait4_maxrss_kib"))
                continue
            p = d/"progress.json"
            sample = json.loads(p.read_text()) if p.exists() else {}
            records[d.name] = dict(last=sample.get("last") or "no marker", recorded=False,
                                   seconds=sample.get("seconds"), peak_kib=sample.get("sampled_peak_kib"),
                                   sample_unix=sample.get("unix"))
        result["batches"][batch] = dict(container=proc.stdout.strip(), records=records,
                counts=dict(Counter(v["last"] for v in records.values())))
    return result


if __name__ == "__main__":
    print(json.dumps(snapshot(sys.argv[1:]),indent=2))
