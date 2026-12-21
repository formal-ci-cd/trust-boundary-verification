from pathlib import Path
from long139 import decode_primary
import sys

s = Path(sys.argv[1]).read_text()
assert decode_primary(s) == "unreachable"
q = "-- specification AG !pr_placement  is true"
assert q in s
assert decode_primary(s.replace(q, q.replace("true", "false"))) == "reach"
assert decode_primary(s.replace("NuSMV > " + q, q)) == "unreachable"
for bad in [
    s.replace(q, ""),
    s.replace(q, q + "\n" + q),
    s.replace("END139_primary", ""),
    s.replace("BEGIN139_go", "BEGIN139_total"),
    s.replace(q, q.replace("pr_placement", "pr_placement_context")),
    s.replace("No deadlock state exists", ""),
    s + "\nTYPE ERROR",
    s.replace(q, "") + "\n" + q,
]:
    assert decode_primary(bad) == "unknown"
print("in-window checks verified")
