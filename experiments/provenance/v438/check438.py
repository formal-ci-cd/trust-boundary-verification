"""Self checks and frozen forecast. The input supplier provides no answers."""

import gzip
import hashlib
import json
import sys
from pathlib import Path

from solve438 import solve

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v431"))
from design431 import inputs, key, settings


def need(ok, what):
    if not ok:
        raise ValueError(what)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def run(files):
    return solve(*(files[k] for k in ("source.yml", "reader.yml", "settings.json")))


def tests():
    # One deposit with a late sender choice, versus a choice before the last deposit.
    small = inputs("NZp", "0", "0", "0", "SF", "rw", "0")
    q = run(small)
    n = "no_delivery_object_0_"
    need(q[n + "saved_entry_three"] and not q[n + "sent_entry_both_received"]
         and q[n + "sent_entry_gain"] and q[n + "sent_entry_plain"], "post")
    q = run(inputs("NRA", "0", "1", "0", "SF", "rw", "0"))
    p = "no_delivery_object_2_"
    need(q[p + "saved_same_initial"] and not q[p + "saved_entry_both_received"], "prior")
    q = run(inputs("NN", "0", "0", "1", "AA", "ww", "u"))
    need(q[n + "saved_entry_gain"] and q[n + "saved_entry_plain"]
         and not q[n + "saved_same_initial"], "token")
    # Extra sizes and mixed continue-on-error, outside the measured panel.
    many = inputs("NNRRRA", "0", "1", "0", "ZZAAF", "rrrwr", "0")
    src = many["source.yml"].replace(b"continue-on-error: false", b"continue-on-error: true", 1)
    q = run({**many, "source.yml": src})
    need(len(q) == 123 and not q["no_delivery_object_1_saved"] and q[p + "saved"]
         and not q[p + "sent"] and q["no_delivery_object_5_sent_entry_three"], "6x5")
    q = run(inputs("N", "0", "1", "1", "A", "r", "0"))
    need(len(q) == 23 and q[n + "sent_entry_plain"] and not q[n + "sent_entry_gain"], "1x1")
    for file, old, new in (
        ("source.yml", b"item0.txt", b"../escape.txt"),
        ("source.yml", b"path: item1.txt", b"path: '*.txt'"),
        ("source.yml", b"if: false", b"if: failure()"),
        ("source.yml", b"uses: actions/", b"uses: thirdparty/"),
        ("source.yml", b"name: Notes", b"name: Notes\nname: Other"),
        ("source.yml", b"name: Notes", b"name: &x Notes"),
        ("source.yml", b"name: Notes", b"name: !!str Notes"),
        ("reader.yml", b"actions: read", b"actions: write"),
        ("reader.yml", b"contents: write", b"contents: unknown"),
        ("reader.yml", b"workflow_run.id", b"other.id"),
        ("reader.yml", b"'failure'", b"'cancelled'"),
        ("settings.json", b'"fork":true', b'"fork":1'),
        ("settings.json", b'"fork":true', b'"fork":true,"fork":true'),
        ("settings.json", b'"send_write_tokens":false', b'"send_write_tokens":null'),
        ("settings.json", b'"disable_cancel_input":true', b'"disable_cancel_input":false'),
    ):
        changed = small[file].replace(old, new, 1)
        need(changed != small[file], old)
        try:
            run({**small, file: changed})
        except ValueError:
            continue
        raise ValueError(("accepted", new))


def predict():
    data = {}
    for args in settings():
        k = key(*args)
        y = inputs(*args)
        q = run(y)
        need(k not in data and all(type(v) is bool for v in q.values()), k)
        labels = sorted(q)
        data[k] = {
            "inputs": sha(encode({n: sha(v) for n, v in y.items()})),
            "names": sha(encode(labels)),
            "bits": "".join("1" if q[n] else "0" for n in labels),
        }
    need(len(data) == 4608 and sum(len(r["bits"]) for r in data.values()) == 255744,
         "scope")
    return data


def registration(data):
    files = ["read_yaml.rb", "read438.py", "solve438.py", "check438.py", "plan.md"]
    return {**{f: sha((D / f).read_bytes()) for f in files},
            "predictions": sha(encode(data))}


def compare(data):
    observed = {}
    for stage, digest in (
        ("pilot", "b16e02951da850849251d6266553a6e7d8304f4d4843fb4814d13885a29a910a"),
        ("rest", "3c6577ec2bc6d35ffdd15fbe0d33b0d7c80bc3be4d32a6c5f1f9bc60d288fb3d"),
    ):
        raw = (D.parent / "v433" / (stage + ".json.gz")).read_bytes()
        need(sha(raw) == digest, stage)
        rows = json.loads(gzip.decompress(raw))["rows"]
        need(not observed.keys() & rows.keys(), stage)
        observed.update(rows)
    need(observed.keys() == data.keys(), "cohort")
    total = differences = 0
    for k, d in data.items():
        r = observed[k]
        need("unknown" not in r and r["inputs"] == d["inputs"] and r["names"] == d["names"]
             and r["diagnostics"] == ["cache-inventory-closed"]
             and set(r["bits"]) <= {"0", "1"}, k)
        for offset, (bit, value) in enumerate(zip(d["bits"], r["bits"], strict=True)):
            total += 1
            if bit != value:
                differences += 1
                print("difference", k, offset, bit, value)
    print(len(data), "settings,", total, "answers,", differences, "differences")
    need(not differences, "answer mismatches")


if __name__ == "__main__":
    tests()
    data = predict()
    reg = registration(data)
    if sys.argv[1:] == ["--forecast"]:
        print(json.dumps(reg, indent=2, sort_keys=True))
    elif len(sys.argv) == 1:
        need(reg == json.loads((D / "forecast.json").read_bytes()), "forecast changed")
        compare(data)
    else:
        sys.exit("usage: check438.py [--forecast]")
