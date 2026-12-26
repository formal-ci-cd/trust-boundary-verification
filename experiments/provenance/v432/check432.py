"""Check the two saved runs of the same pre-fix binary. No subprocesses."""

import gzip
import json
from pathlib import Path

D = Path(__file__).resolve().parent
first, repeat = [json.loads((D / n).read_bytes()) for n in ("results.json", "retest.json")]
reference = json.loads(gzip.decompress((D.parent / "v430/pilot.json.gz").read_bytes()))
assert first["tools"] == repeat["tools"] == reference["tools"]
rows = repeat["rows"]
assert rows.keys() == first["rows"].keys() and len(rows) == 25
edits = {k for k in rows if rows[k] != first["rows"][k]}
assert edits == {"standard-prefix", "ag-prefix", "standard-bad_query"}
assert all(first["rows"][k]["solver_exit"] == 1 and rows[k]["solver_exit"] == 0 for k in edits)

controls = {"standard-control", "tables-control", "ag-control", "ag-early"}
for name in controls:
    r = rows[name]
    w, = r["paths"]
    assert r["exit"] == 0 and r["initial"] == [True, True] and w["transition_ok"] and w["target"]
    assert w["sources"] == ([[]] if name == "ag-early" else [["child-1"], ["child-0"], []])
    assert w["inputs"] == ([] if name == "ag-early" else [["1", "1"], ["1", "0"]])
for case, status in [("empty", "empty-initial-domain"), ("deadlock", "non-total-model"),
                     ("syntax", "verification-failed"), ("sat_hang", "timeout")]:
    r = rows["ag-" + case]
    assert r["exit"] != 0 and r["status"] == status and not r["paths"]
assert rows["standard-utf8"]["exit"] != 0 and rows["standard-utf8"]["status"] is None
accepted = {k for k, r in rows.items() if r["exit"] == 0} - controls
bad_paths = {k for k in accepted if any(not w["transition_ok"] or not w["target"] for w in rows[k]["paths"])}
retained = {k for k, r in rows.items() if r["exit"] != 0 and r["paths"]}
assert bad_paths == {"standard-dcx", "tables-dcx", "standard-prefix", "ag-prefix", "ag-render"}
assert accepted - bad_paths == {"standard-contradiction", "standard-error", "ag-sat_conflict"}
assert retained == {"standard-exit1", "tables-exit1", "standard-no_exit", "standard-missing_total",
                    "standard-missing_probe", "standard-bad_query"}
assert rows["ag-render"]["paths"][0]["inputs"] == [["1", "1"], ["1", "1"]]
assert all(rows[k]["replayed"] is True for k in ("ag-render", "ag-prefix", "ag-sat_conflict"))
for label, group in [("invalid paths", bad_paths), ("diagnostics", accepted - bad_paths),
                     ("retained after failure", retained)]:
    print(label, len(group), *sorted(group))
