"""Match the previously long-running witness with the byte archive of the state-fixed trial."""

import gzip
import sys

from scale495 import NAME, D, audit, encode, read, require, sha

sys.path.insert(0, str(D.parent / "v492"))
import pin492

rows = {}
for g in ("pilot", "rest"):
    doc = read((D / f"{g}.json").read_bytes())
    audit(g, doc)
    rows.update(doc["rows"])
xs, actors = pin492.initial(gzip.decompress((pin492.D / "fixed.xml.gz").read_bytes()))
us = read((pin492.D / "results.json").read_bytes())["all"]["inputs"]
row = rows[pin492.KEY]
require(
    row["paths"][NAME][:4]
    == [len(actors), len(actors), sha(encode(xs)), sha(encode(us))],
    "captured",
)
for k, r in sorted(rows.items()):
    print(k, r.get("unknown", "complete"), r["elapsed_ms"], r["rss_bytes"])
