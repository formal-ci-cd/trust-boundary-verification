"""Read-only on the experiment host. Stream bounded copies, never edit an active file."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import time


def snapshot(stream):
    start = time.time()
    with tarfile.open(fileobj=stream,mode="w|gz") as tar:
        def add(path, data):
            entry = tarfile.TarInfo(str(path))
            entry.size = len(data)
            tar.addfile(entry,io.BytesIO(data))

        hashes = {}
        for label, batch in [("deep","night-deep1"),("paired","night-paired-depth")]:
            src = Path(batch)/"data/run"
            add(label+"/plan.json",(src/"plan.json").read_bytes())
            for d in sorted(src.glob("*/")):
                prefix = label+"/"+d.name
                hashes[prefix] = hashlib.sha256((d/"model.smv").read_bytes()).hexdigest()
                if (d/"result.json").exists():
                    add(prefix+"/result.json",(d/"result.json").read_bytes())
                for name in ("request.txt","progress.json","nusmv.log","telemetry.jsonl"):
                    data = (d/name).read_bytes()
                    if name=="telemetry.jsonl":
                        data = data[:data.rfind(b"\n")+1]
                    add(prefix+"/"+name,data)
        add("snapshot.json",json.dumps(dict(start=start,end=time.time(),models=hashes)).encode())


if __name__=="__main__":
    snapshot(sys.stdout.buffer)
