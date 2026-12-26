"""Same workflows and compiled models, with direct inversion of the saved-entry question bits."""

import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v499"))
from side499 import EXACT, PILOT, answers, build, ident
from trial499 import encode, load, read, require, sha

HOME = V.parents[1] / "examples/receipt-contention"


def compare():
    old = load(V / "v499/pilot.json.gz")["rows"]
    doc = read((D / "summary.json").read_bytes())
    require(
        doc["binary"] == read((V / "v500/controls.json").read_bytes())["cli"], "binary"
    )
    seen = set()
    for x in doc["cases"]:
        token = {"granted": "1", "denied": "0", "either": "u"}[x["token"]]
        split = {"atomic": "0", "split": "1"}[x["overwrite"]]
        key = ident(PILOT, token, split)
        require(key not in seen, key)
        seen.add(key)
        ref = old[key]
        files = build(PILOT, token, split)
        sig = x["sha256"]
        require(
            sha(encode({k: sha(b) for k, b in files.items()})) == ref["source"]
            and all(sig[k] == sha(v) for k, v in files.items()),
            key,
        )
        for f in ("source.yml", "reader.yml"):
            require((HOME / f).read_bytes() == files[f], f)
        cfg = read((HOME / "settings.json").read_bytes())
        if token != "u":
            cfg["send_write_tokens"] = token == "1"
        cfg["split_artifact_overwrite"] = split == "1"
        require(
            encode(cfg) == files["settings.json"]
            and sig["pair.smv"] == ref["model"]
            and sig["pair.smv.map.json"] == ref["mapping"],
            key,
        )
        values = dict(zip(sorted(answers("F", "u")), ref["positive"], strict=True))
        require(x["write_gain"] == (values["no_pr_artifact_boundary"] == "1"), key)
        for phase in ("saved", "sent"):
            hit = []
            for mask, suffix in enumerate(EXACT):
                if values[f"no_delivery_object_3_{phase}_entry_{suffix}"] == "1":
                    hit.append(
                        "".join(c for j, c in enumerate("GPM") if mask & (1 << j))
                    )
            require(x[phase] == sorted(hit), (key, phase))
    require(seen == old.keys() and len(seen) == 6, "design")
    print("One workflow pair, 6 matching models, maps and outcome comparisons")


if __name__ == "__main__":
    compare()
