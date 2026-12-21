"""Only the eight byte-pinned, synthetic v166 teaching cases are allowed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v166"))
from trial import CHAIN, PIN, dump, inputs, need, read, sha

PAIRS = [("g021", "g029"), ("g041", "g049"), ("h025", "h029"), ("h033", "h037")]


def prepare(src, d, audit):
    result = {}
    if not audit:
        d.mkdir()
        for name in ["codeql", "zizmor"]:
            (d / name).mkdir()
    for pair in PAIRS:
        prefix = pair[0][0]
        root = src if prefix == "g" else src / "chain"
        raw = (root / "index.json").read_bytes()
        need(sha(raw) == (PIN if prefix == "g" else CHAIN), "source")
        idx = read(raw)
        for k in pair:
            blobs = inputs(root, k, idx[k])
            name = sha(blobs["source.yml"] + b"\0" + blobs["reader.yml"])[:16]
            unit = d / "inputs" / "0" / name / ".github/workflows"
            if not audit:
                unit.mkdir(parents=True)
            hashes = {}
            for n in ["source.yml", "reader.yml"]:
                if not audit:
                    (unit / n).write_bytes(blobs[n])
                need((unit / n).read_bytes() == blobs[n], k)
                hashes[n] = sha(blobs[n])
            need({p.name for p in unit.iterdir()} == set(hashes), "extra files")
            result[k] = {"name": name, "hashes": hashes, "p2": idx[k]["expected"]["p2"]}
        l, r = [result[i] for i in pair]
        need(
            l["hashes"]["source.yml"] == r["hashes"]["source.yml"]
            and l["p2"] != r["p2"],
            "pair",
        )
    need(
        {p.name for p in (d / "inputs/0").iterdir()}
        == {r["name"] for r in result.values()}
        and len(result) == 8,
        "panel",
    )
    if not audit:
        dump(d / "cases.json", result)
    need(read((d / "cases.json").read_bytes()) == result, "index")
    return result


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
