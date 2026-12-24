"""Check the matched probes, hash identities and costs in the two original cohorts."""

from pathlib import Path
from statistics import median

from test328 import assess, paired, read, registry, require, sha

P = Path(__file__).parent


def report(data, large):
    assess(data, large)
    ref = registry() if large else paired()
    seen = {}
    for k, r in data["rows"].items():
        n = ref[k]["args"][0]
        require(
            r["helpers"] == n - 1 and r["after"] == 18 and r["before"] > r["after"],
            "counts",
        )
        for mode, identity in ([("full", "source")] if not large else []) + [
            ("compact", "reduced")
        ]:
            obs = r[mode]
            require(
                obs["model"] == r[identity]
                and not obs["errors"]
                and not obs["timeout"]
                and obs["exit"] == 0
                and obs["elapsed_ms"] > 0,
                k,
            )
            require(
                seen.setdefault(obs["model"], obs["answers"]) == obs["answers"],
                "repeat",
            )
    groups = sorted({v["args"][0] for v in ref.values()})
    for size in groups:
        matches = [r for k, r in data["rows"].items() if ref[k]["args"][0] == size]
        print(
            size,
            len(matches),
            matches[0]["before"],
            matches[0]["after"],
            *[
                round(median(t), 2)
                for t in (
                    [r["ms"] for r in matches],
                    [r["compact"]["elapsed_ms"] for r in matches],
                    [r["full"]["elapsed_ms"] for r in matches]
                    if not large
                    else [float("nan")],
                )
            ],
        )
    print(
        "distinct source",
        len({r["source"] for r in data["rows"].values()}),
        "reduced",
        len({r["reduced"] for r in data["rows"].values()}),
    )


if __name__ == "__main__":
    for large, name in [(False, "small"), (True, "large")]:
        p = P / (name + ".json")
        print(name, sha(p.read_bytes()))
        d = read(p.read_bytes())
        require(
            d["tools"]
            == [
                "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279",
                "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
            ],
            "tools",
        )
        report(d, large)
