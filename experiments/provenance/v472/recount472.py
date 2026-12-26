"""Read only the archived independent calculation and public input indices."""

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v468"))
import inputs468 as source

raw = (D / "independent472.json.gz").read_bytes()
assert source.sha(raw) == "084039833ddd48177c1effd1d839539a31100cd4a9cf81d5706de29a1a8e4c14"
r = json.loads(gzip.decompress(raw))
conditions = ("SFrw-u", "SFrw-1", "SFwr-u", "SFwr-1")
assert len(r) == 69504 and r.keys() == {str(i) for i, spec in enumerate(source.settings()) if spec[-1] == "SFrw"}
fixed_regular = Counter()
joint = Counter()
for i, row in r.items():
    assert set(row) == set(conditions) and set(row.values()) <= {"100", "110", "111"}
    item = tuple(row[c] for c in conditions)
    joint[item] += 1
    dag, modes, _, fixed, _, _ = source.at(int(i))
    if modes == "NNNN" and fixed == "1":
        targets = {b for j, (_, b) in enumerate(source.EDGES) if dag & (1 << j)}
        gain = bool(set("ac") - targets)
        assert item == ("111", "111" if gain else "110", "100", "100")
        fixed_regular[gain] += 1
assert fixed_regular == {True: 1408, False: 764}
assert r["8468"]["SFrw-1"] == "110" and r["8476"]["SFrw-1"] == "111"
for c in conditions:
    print(c, dict(Counter(row[c] for row in r.values())))
print("joint", joint)
print("fixed regular", fixed_regular)
