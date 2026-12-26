"""Only the pinned input series, hand calculation and small progress-vector examples."""

from itertools import product
import json

from scale476 import D, SIZES, encode, need, pc_lower_bound, selected, sha, verify

PIN = "703f3ffef225dbd55a3f392ec330642ad7350f2608d01f16f3692a944dab0676"
PRIOR = "b5d517e5d1d89b1bc98d9d5884f3915b08a2f71ba06e854d1677113dafc09a5f"


def check():
    registered = (D / "expected.json").read_bytes()
    need(sha(registered) == PIN and registered == encode(verify()), "registration")
    old = (D.parent / "v457/expected.json").read_bytes()
    need(sha(old) == PRIOR, "v457 registration")
    registry, prior = [json.loads(x) for x in (registered, old)]
    for k, group, y, want in selected():
        n, suffix = k.split("-", 1)
        need(group == ("pilot" if k in ("56-chain-K-write", "56-chain-R-write") else "rest"), k)
        need(all(want.values()) and int(n) in SIZES, k)
        for field in ("initial", "exact"):
            need(registry[field][k] == prior[field]["10-" + suffix] == prior[field]["48-" + suffix], k)
        s = y["source.yml"]
        need(s.count(b"      - run:") == int(n) + 3, k)
        need(s.count(b"actions/upload-artifact@v4") == int(n) + 3, k)
    # Count only the selected PC vectors for up to four auxiliary jobs.
    for m in range(1, 5):
        wide = list(product(range(4), repeat=m))
        chain = [p for p in wide if all(p[i-1] == 3 or p[i] == 0 for i in range(1, m))]
        need(len(wide) == 4**m and len(chain) == 1 + 3*m, m)
    for n in SIZES:
        print(n, {kind: pc_lower_bound(n, kind) for kind in ("chain", "wide")})
    print("12 inputs, 768 exact bits, 96 common initial answers, 24 primary answers")


if __name__ == "__main__":
    check()
