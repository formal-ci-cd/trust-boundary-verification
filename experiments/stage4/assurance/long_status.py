"""Turn a verified XEON snapshot into a dated, non-verdict table."""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from compact import read,require

EXPECTED={"safety-v1":20,"october-v1":8,"induction-v2":20,"assurance-context1":14,
          "assurance-bdd":10,"assurance-retry-dual":1}
JST=timezone(timedelta(hours=9))


def summarize(snapshot):
    t=datetime.fromisoformat(snapshot["utc"])
    require(t.tzinfo is not None,"naive timestamp")
    for name,n in EXPECTED.items():
        batch=snapshot["batches"][name]
        state,exit_code,oom=batch["container"].split()
        records=batch["records"]
        require(len(records)==n,name)
        completed=[r for r in records.values() if r["recorded"]]
        waiting=[r for r in records.values() if not r["recorded"]]
        active=[r for r in waiting if r.get("sample_unix") and
                -60 <= t.timestamp()-r["sample_unix"] <= 90 and state=="running"]
        counts={k:sum(r["last"]==k for r in completed) for k in ("answered","inconclusive","timeout","invalid")}
        yield dict(snapshot_jst=t.astimezone(JST).isoformat(timespec="seconds"),batch=name,
                   state=state,oom_seen=oom,total=n,**counts,other=len(completed)-sum(counts.values()),
                   recent=len(active),no_recent_sample=len(waiting)-len(active),
                   max_sampled_running_kib=max((r["peak_kib"] or 0 for r in active),default="NA"),
                   max_elapsed_running_s=max((r["seconds"] or 0 for r in active),default="NA"))


if __name__=="__main__":
    data=list(summarize(read(Path(sys.argv[1]))))
    with Path(sys.argv[2]).open("x") as f:
        writer=csv.DictWriter(f,data[0],lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)
    print("active samples",sum(r["recent"] for r in data))
