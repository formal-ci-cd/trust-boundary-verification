"""Recount held-out answers against public settings and challenge existing recount checks."""

import json
import re
import sys
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from pathlib import Path

from serial319 import V, audit, need

sys.path[:0] = [str(V / "v315"), str(V / "v313")]
from compare315 import summarize
from panel310 import cases, encode, registry
from test313 import LOCK, report

HERE = Path(__file__).parent


def load(path):
    return json.loads(path.read_bytes())


def rows(data):
    out = {}
    for k, bits, probe, log in data:
        need(k not in out and bits is not None and re.fullmatch("[01]+", bits), k)
        need(all(re.fullmatch("[0-9a-f]{64}", x) for x in (probe, log)), k)
        out[k] = bits
    return out


def panels():
    # Use only the parameters of v310; ignore its expected bits to derive the stages.
    inputs = {f"{x.split}-{i:04d}": x for i, x in enumerate(cases())}
    summary = {}
    for split, (pin, n) in LOCK.items():
        data = load(V / "v313" / (split + ".json"))
        bits = rows(data["rows"])
        need(
            data["pin"] == sha256(encode(registry(split))).hexdigest() == pin
            and bits.keys() == {k for k, v in inputs.items() if v.split == split}
            and len(bits) == n,
            split,
        )
        fields = Counter()
        yaml = Counter()
        unpaired = []
        for k, v in bits.items():
            c = inputs[k]
            f = c.files()
            yaml[(f["source.yml"], f["reader.yml"])] += 1
            endpoints = sorted(
                (w[0], r[0]) for w in c.writers for r in c.readers if w[1] == r[1]
            )
            seen = {pair for pair, x in zip(endpoints, v[5:], strict=True) if x == "1"}
            writes = {
                site[0]
                for site, x in zip(c.writers, c.writer_bits, strict=True)
                if x == "1" and (not c.fork or c.send)
            }
            readers = {
                site[0]
                for site, x in zip(c.readers, c.reader_bits, strict=True)
                if x == "1"
            }
            high = {(s, t) for s, t in seen if t in readers}
            elevated = {pair for pair in high if pair[0] not in writes}
            # In all three panels a file always exists at one of the uploads.
            stages = (
                [True, True, bool(seen), bool(high), bool(elevated)]
                if c.fork
                else [False] * 5
            )
            need([x == "1" for x in v[:5]] == stages, k)
            if (
                c.fork
                and high
                and any(s not in writes for s, _ in seen)
                and not elevated
            ):
                unpaired.append(k)
            fields[v[:5]] += 1
        need(set(yaml.values()) == {6}, split)
        summary[split] = {
            "yaml_pairs": len(yaml),
            "settings": n,
            "stage_patterns": fields,
            "answer_patterns": len(set(bits.values())),
            "reachable_edges": sum(v[5:].count("1") for v in bits.values()),
            "unpaired_only": unpaired,
        }
    return summary


def deletion():
    record = load(V / "v315/results.json")
    src = rows(load(V / "v313/sensitivity.json")["rows"])
    by = {k: rows(v) for k, v in record["rows"].items()}
    need(
        src == by["atomic-0"] == by["split-0"]
        and by["atomic-1"] == by["split-1"]
        and src.keys() == by["atomic-1"].keys(),
        "deletion arms",
    )
    delta = []
    for k, v in src.items():
        after = by["atomic-1"][k]
        changes = [i for i, (a, b) in enumerate(zip(v, after, strict=True)) if a != b]
        if changes:
            need(all(v[i] == "1" for i in changes), k)
            delta.append([k, changes])
    need(
        len(delta) == 12
        and all(x == ([4, 5] if k == "sensitivity-0447" else [5]) for k, x in delta),
        "bit columns",
    )
    return delta


def accepted(f, doc):
    try:
        with redirect_stdout(StringIO()):
            f(doc)
    except (KeyError, ValueError, TypeError):
        return False
    return True


def challenges():
    # Deliberately damage copies in memory; never edit the submitted data.
    original = load(V / "v313/test.json")
    results = {}
    for tag in ("wrong_binary", "missing_hashes", "wrong_bits", "missing_case"):
        d = deepcopy(original)
        if tag == "wrong_binary":
            d["tools"][0] = "0" * 64
        elif tag == "missing_hashes":
            d["rows"] = [r[:2] for r in d["rows"]]
        elif tag == "wrong_bits":
            d["rows"][0][1] = "1" + d["rows"][0][1][1:]
        else:
            d["rows"].pop()
        results["report313_" + tag] = accepted(report, d)
    for tag in ("skip_unknown", "zeroed_answer"):
        d = load(V / "v315/results.json")
        row = d["rows"]["split-1"][0]
        need("1" in row[1], "negative sentinel")
        row[1] = None if tag == "skip_unknown" else "0" * len(row[1])
        results["summarize315_" + tag] = accepted(summarize, d)
    return results


def saved_records(extra=None):
    records = load(HERE / "frozen.json")
    for name, expected in records.items():
        need(sha256((V / name).read_bytes()).hexdigest() == expected, name)
    header, *rows312 = map(
        json.loads, (V / "v312/answers.jsonl").read_bytes().splitlines()
    )
    tools = header["tools"]
    for g in LOCK:
        need(load(V / f"v313/{g}.json")["tools"] == tools, g)
    later = load(V / "v315/results.json")["tools"]
    need(later[0] != tools[0] and later[1] == tools[1], "solver")
    if extra:
        for group in LOCK:
            name = group + ".json"
            need(
                (V / "v313" / name).read_bytes()
                == (extra / "receipt312-9c40b97" / name).read_bytes(),
                name,
            )
        need(
            (V / "v315/results.json").read_bytes()
            == (extra / "receipt312-4206258/verified.json").read_bytes(),
            "v315",
        )
        raw = (extra / "receipt312-8612299/verified.json").read_bytes()
        record = json.loads(raw)
        need(
            sha256(raw).hexdigest() == header["source"] and record["tools"] == tools,
            "source",
        )
        need([r[:2] for r in record["rows"]] == rows312, "answers")
        rows(record["rows"])


def main():
    args = sys.argv[1:]
    need(len(args) <= 1, "arguments")
    saved_records(Path(args[0]) if args else None)
    observations = {
        "serial": audit(),
        "panels": panels(),
        "deletion_delta": deletion(),
        "mutation_function_returned_normally": challenges(),
    }
    p = HERE / "audit.json"
    need(load(p) == observations, "saved audit")
    print(json.dumps(observations, sort_keys=True))


if __name__ == "__main__":
    main()
