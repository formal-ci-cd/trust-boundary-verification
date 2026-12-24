"""Audit the fixed reference and count settings, not executions."""

from hashlib import sha256

from panel320 import ARMS, encode, registry

PIN = "d7a9cb5622eb5fc415bd54ec7f9b2e1653b8127d0654c0aa0c68e550e301dc57"


def need(ok, label):
    if not ok:
        raise ValueError(label)


def check(rows):
    need(len(rows) == 960 and sha256(encode(rows)).hexdigest() == PIN, "registration")
    hashes = [r["hashes"] for r in rows.values()]
    need(len({tuple(v.values()) for v in hashes}) == 960, "duplicates")
    need(len({(v["source.yml"], v["reader.yml"]) for v in hashes}) == 768, "yaml pairs")
    for k, r in rows.items():
        for arm in ARMS:
            boundary = r[arm]["boundary"]
            for stage in ("C", "D"):
                p = boundary[stage]
                need(r[arm]["receipt"][stage]["all_y"], k)
                need(p["seen"] and p["stall"] and not p["trap"], k)
                need(p["all_y"] == (p["any"] == [True, False, False, False]), k)
                need(p["entry"][2] == p["any"][2], k)
            need(
                not boundary["D"]["any"][2]
                and boundary["C"]["all_y"] == boundary["D"]["all_y"],
                k,
            )
        need(r["preselected"]["boundary"]["D"] == r["optional"]["boundary"]["D"], k)
        need(
            not r["optional"]["boundary"]["C"]["all_y"]
            or r["success"]["boundary"]["C"]["all_y"],
            k,
        )
    for arm in ARMS:
        states = [r[arm]["boundary"]["C"] for r in rows.values()]
        print(
            arm,
            "entry",
            sum(p["entry"][0] for p in states),
            "any",
            sum(p["any"][0] for p in states),
            "later only",
            sum(p["any"][0] and not p["entry"][0] for p in states),
            "branch",
            sum(p["any"][2] for p in states),
            "all",
            sum(p["all_y"] for p in states),
        )


if __name__ == "__main__":
    check(registry())
