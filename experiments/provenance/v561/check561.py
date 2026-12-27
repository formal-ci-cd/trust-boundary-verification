"""Compare sets of observable outcomes, not just existential consistency."""

import sys
from pathlib import Path

from observe561 import observe
from predict561 import D, decode, digest, encode, formula, need, read_file


def score(obs, pred):
    extra, q = formula()
    need(
        encode(pred["inputs"])
        == encode(
            {
                f: digest((D / f).read_bytes())
                for f in ["source.yml", "reader.yml", "settings.json"]
            }
        )
        and pred["ctl"] == digest(extra),
        "commitment",
    )
    forecast = decode(q, pred["answers"])
    need(
        forecast == pred["forecast"]
        and encode([x["choice"] for x in obs]) == encode(list(range(8))),
        "coverage",
    )
    result = {}
    labels = []
    for x in obs:
        files = x["inventory"]
        need(all(type(x[f]) is bool for f in ("receipt", "read")), "boolean")
        need(
            files
            == sorted(
                n
                for i, n in enumerate(["a.txt", "z.txt", ".omit"])
                if x["choice"] & (1 << i)
            ),
            "enumeration",
        )
        need(x["zip"] == [n for n in files if not n.startswith(".")], "contents")
        labels.append(str(int(x["receipt"])) + str(int(x["read"])))
    need(
        labels == ["00", "11", "10", "11", "00", "11", "10", "11"],
        "registered expectation",
    )
    for i, k in enumerate(["unobserved", "named_only", "named_and_remaining"]):
        expected = {}
        observed = {}
        for x, y in zip(obs, labels, strict=True):
            # No choice number, ZIP or outcome is used for this projection.
            names = x["inventory"]
            selected = [n for n in names if n != "a.txt" and not n.startswith(".")]
            key = [
                "any",
                "a" + str(int("a.txt" in names)),
                "a" + str(int("a.txt" in names)) + "z" + str(int(bool(selected))),
            ][i]
            observed.setdefault(key, set()).add(y)
            expected[x["choice"]] = forecast[key]
        need(
            {k: sorted(v) for k, v in observed.items()}
            == {k: forecast[k] for k in observed},
            "projected set",
        )
        result[k] = {
            "fibres": {n: sorted(v) for n, v in observed.items()},
            "included": sum(y in expected[n] for n, y in enumerate(labels)),
            "unique_correct": sum([y] == expected[n] for n, y in enumerate(labels)),
            "extra_pairs": sum(len(r) - 1 for r in expected.values()),
        }
    need([v["unique_correct"] for v in result.values()] == [0, 4, 8], "unique")
    # Enumerate all subsets of the three pre-upload presence bits. Keep collisions.
    collisions = {}
    for subset in range(8):
        by_value = {}
        for n, y in enumerate(labels):
            by_value.setdefault(n & subset, set()).add(y)
        collisions[str(subset)] = sum(len(s) > 1 for s in by_value.values())
    need([n for n, c in collisions.items() if c == 0] == ["3", "7"], "feature sets")
    result["conflicting_groups_by_mask"] = collisions
    return result


if __name__ == "__main__":
    obs = read_file(D / "observed.json")
    data = score(obs, read_file(D / "predict.json"))
    if len(sys.argv) > 1:
        need(encode(obs) == encode(observe(Path(sys.argv[1]))), "raw export")
    if (D / "score.json").exists():
        need(encode(data) == (D / "score.json").read_bytes(), "saved score")
    sys.stdout.buffer.write(encode(data))
