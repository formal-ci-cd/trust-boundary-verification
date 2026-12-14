"""Read a local copy of both XEON result directories. Only completed logs are scored."""
import csv
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from safety_only import KEYS, LIMIT, decode, read, request, sha

JST = timezone(timedelta(hours=9))


def collect(snapshot):
    with Path(__file__).with_name("xeon-results.csv").open() as f:
        prior = {r["id"]: r for r in csv.DictReader(f)}
    rows = []
    for label in ("safety-v1", "october-v1"):
        root = snapshot / label / "data/run"
        plan = read(root / "plan.json")
        if plan["limit"] != LIMIT or plan["solver"] != "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f":
            raise ValueError(label)
        if label == "safety-v1":
            if plan["models"] != {k: r["model_sha256"] for k, r in prior.items()} or plan["request"] != request():
                raise ValueError("different model or query")
            cases = {k: dict(model=v) for k, v in plan["models"].items()}
        else:
            cases = plan["cases"]
            if cases != read(snapshot.parent / "full-context/index.json") or plan["properties"] != KEYS:
                raise ValueError("different full-context set")
        for key, case in sorted(cases.items()):
            d = root / key
            r = dict(batch=label, id=key, status="compile-error", marker="", wall_s="", sampled_peak_kib="",
                     last_sample_jst="", same_as_full="NA", **{k: "NA" for k in KEYS},
                     model=case.get("model", ""), log_sha="")
            if "error" not in case:
                p = read(d / "progress.json")
                if (d / "request.txt").read_text() != request():
                    raise ValueError(key)
                r.update(status="pending", marker=p["last"], wall_s=p["seconds"],
                         sampled_peak_kib=p["sampled_peak_kib"],
                         last_sample_jst=datetime.fromtimestamp(p["unix"], JST).isoformat(timespec="seconds"))
                if (d / "run.json").exists():
                    a = read(d / "run.json")
                    if (a["id"] != key or a["model"] != case["model"] or a["totality_checked"]
                            or a["request_sha"] != sha(d / "request.txt") or a["log_sha"] != sha(d / "nusmv.log")):
                        raise ValueError(key)
                    proc = a["solver"]
                    r.update(status=a["status"], wall_s=proc["wall_s"], log_sha=a["log_sha"],
                             sampled_peak_kib=proc["sampled_peak_kib"], marker=next(reversed(proc["observed_s"]), ""))
                    if a["status"] == "answered":
                        ans = decode((d / "nusmv.log").read_text())
                        if proc["rc"] or proc["timeout"] or not ans or ans != a["answers"]:
                            raise ValueError(key)
                        r.update(ans)
                        if key in prior and prior[key]["verification"] == "answered":
                            r["same_as_full"] = all(str(ans[k]) == prior[key][k] for k in KEYS)
                    elif a["answers"] is not None or (a["status"] == "timeout") != proc["timeout"]:
                        raise ValueError(key)
            rows.append(r)
    return rows


if __name__ == "__main__":
    records = collect(Path(sys.argv[1]))
    w = csv.DictWriter(sys.stdout, fieldnames=list(records[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(records)
