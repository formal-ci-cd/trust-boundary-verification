"""Verify preregistered input bytes, expected lookup, and independent counts."""

from hashlib import sha256

from panel310 import data, encode, registry

LOCK = {
    "dev": ("5564d69faa8120a6e9bc88f6b47887ba59b7e847d2cd2c33c4ec7a9069accaa6", 36),
    "test": ("fd4e7d7719599d30f1952c1f1479f46673305688509508bf36a389357a7a2033", 480),
    "sensitivity": (
        "69af439440f2868c96e67ec5ad281f167162526e4af3cb07d1e004f24c1e953c",
        24,
    ),
}


def need(x, description):
    if not x:
        raise ValueError(description)


def check():
    keys = set()
    hashes = set()
    modes = set()
    for split, (pin, n) in LOCK.items():
        rows = registry(split)
        need(len(rows) == n and sha256(encode(rows)).hexdigest() == pin, split)
        for k, files, row in data(split):
            need(k not in keys and row == rows[k] and row["split"] == split, k)
            keys.add(k)
            ident = tuple(row["hashes"].values())
            need(
                ident not in hashes
                and all(
                    sha256(buf).hexdigest() == row["hashes"][p]
                    for p, buf in files.items()
                ),
                k,
            )
            hashes.add(ident)
            sig = (
                files["source.yml"].count(b"      - uses:"),
                files["reader.yml"].count(b"      - uses:"),
                b"overwrite: true" in files["source.yml"],
            )
            modes.add((sig, split))
            a = row["expected"]
            need(
                a == sorted(a, reverse=True) and a[2] == (a[0] and bool(row["routes"])),
                k,
            )
            if split == "sensitivity":
                b = row["allow_preserve"]
                need(
                    a[:4] == b["expected"][:4]
                    and a[4] <= b["expected"][4]
                    and all(p in b["routes"] for p in row["routes"]),
                    k,
                )
        print(split, n, "pinned")
    need(
        len(keys) == 540 and len({sig for sig, _ in modes}) == len(modes) == 3, "split"
    )
    need(keys == registry().keys(), "complete")


if __name__ == "__main__":
    check()
