"""Bind four synthetic inputs to the answers in v433. This does not run scanners."""

import gzip
import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v431"))
from design431 import encode, inputs, predict, sha

PAIRS = [("NN-111-SF-wr-0", "NR-111-SF-wr-0"), ("NZp-000-SF-rw-0", "NZp-000-AF-rw-0")]


def args(key):
    form, flags, guard, rights, token = key.split("-")
    return form, *flags, guard, rights, token


def panel():
    registry = (V / "v431/expected.json").read_bytes()
    pins = json.loads(registry)
    docs = [json.loads(gzip.decompress((V / f"v433/{group}.json.gz").read_bytes()))
            for group in ("pilot", "rest")]
    assert docs[0]["pin"] == docs[1]["pin"] == sha(registry)
    rows = {}
    for left, right in PAIRS:
        for key in (left, right):
            files = inputs(*args(key))
            hashes = {n: sha(data) for n, data in files.items()}
            expected = predict(*args(key))
            observed, = [doc["rows"][key] for doc in docs if key in doc["rows"]]
            assert pins[key][:2] == [hashes, sha(encode(expected))]
            assert observed["inputs"] == sha(encode(hashes)) and "unknown" not in observed
            assert observed["names"] == sha(encode(sorted(expected)))
            assert observed["bits"] == "".join(str(int(expected[n])) for n in sorted(expected))
            assert len(expected) == 43
            rows[key] = {"hashes": hashes, "model": observed["model"], "log": observed["log"],
                         "positive": sorted(n for n, v in expected.items() if v),
                         "scanner": sha(files["source.yml"] + b"\0" + files["reader.yml"])[:16]}
        a, b = [inputs(*args(k)) for k in (left, right)]
        assert a["settings.json"] == b["settings.json"]
        if left.startswith("NN"):
            assert a["reader.yml"] == b["reader.yml"]
            assert a["source.yml"] + b"          overwrite: true\n" == b["source.yml"]
        else:
            assert a["source.yml"] == b["source.yml"]
            assert a["reader.yml"].replace(b"github.event.workflow_run.conclusion == 'success'",
                                          b"always()") == b["reader.yml"]
            assert set(rows[left]["positive"]) ^ set(rows[right]["positive"]) == {
                "no_delivery_object_0_sent_entry_both_received", "no_delivery_object_0_sent_entry_three"}
    assert len({row["scanner"] for row in rows.values()}) == 4
    return rows


if __name__ == "__main__":
    print(json.dumps(panel(), sort_keys=True, indent=2))
