"""Count site changes with the intended sender and receiver fixed."""

import sys
from collections import Counter
from pathlib import Path

from check251 import MODES, PLAN, bits, encode, plan, read, require, sha


def score(path):
    raw = read(path.read_bytes())
    rows = raw["rows"]
    ref = plan()
    require(
        raw["registry"] == PLAN == sha(encode(ref)) and ref.keys() == rows.keys(),
        "registry",
    )
    n = Counter()
    for k, r in rows.items():
        require(set(r) == set(MODES), k)
        spec = ref[k]
        for mode, obs in r.items():
            original = mode == "position"
            expect = spec["position" if original else "intended"]
            require(
                "unknown" not in obs
                and obs["values"] == bits(expect)
                and obs["any"] is spec["any"],
                k,
            )
            require(obs["slot"] == ([1, 0] if original else list(spec["index"])), k)
            require(("path" in obs) == expect[1], k)
            if expect[1]:
                s, t = obs["path"]
                require(0 < s < t, k)
                n[mode] += 1
        for field in ("model", "slot", "values", "id"):
            require(r["id"][field] == r["tracked"][field], (k, field))
        a, b = [r[tag]["values"][1] == "1" for tag in ("position", "id")]
        n["extra"] += a and not b
        n["missed"] += b and not a
        n["same_model"] += 1
    return n


if __name__ == "__main__":
    base = score(Path(__file__).with_name("results.json"))
    for s in sys.argv[1:]:
        require(score(Path(s)) == base, s)
    print(dict(base))
