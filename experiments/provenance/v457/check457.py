"""A five-history hand calculation and one-line input controls."""

from collections import Counter

from design457 import D, encode, histories, initial_snapshot, inspect, need, selected, sha, snapshot


def hand(kind, permission):
    # Failure after the final collision is tolerated only for K.
    paths = {
        ("100-", 0, True),
        ("101-", 2, True),
        ("110-", 1, True),
        ("1110", 2, kind == "R"),
        ("1111", 3, False),
    }
    need(set(histories(kind)) == paths, "sender paths")
    if permission == "write":
        x, xm, x_or_m, x_or_xm = "01000000", "00000100", "01001000", "01000100"
    else:
        x, xm, x_or_m, x_or_xm = "00100000", "00000010", "00101000", "00100010"
    return [
        {"saved": xm, "sent": x},
        {"saved": xm, "sent": x},
        {"saved": x_or_m, "sent": x_or_m} if kind == "K" else {"saved": x_or_xm, "sent": x},
        {"saved": "00001000", "sent": "00001000"},
    ]


def check():
    raw = (D / "expected.json").read_bytes()
    exact, initial = snapshot(), initial_snapshot()
    need(sha(raw) == "b5d517e5d1d89b1bc98d9d5884f3915b08a2f71ba06e854d1677113dafc09a5f"
         and raw == encode({"exact": exact, "initial": initial}), "registration")
    inputs = {k: y for k, _, y, _ in selected()}
    counts = Counter()
    for k, y in inputs.items():
        n, shape, kind, permission = k.split("-")
        need(exact[k] == hand(kind, permission), k)
        need(initial[k] == [{"saved": False, "sent": False}] * 4, k)
        counts[kind, permission] += 1
        if permission == "read":
            write = inputs[f"{n}-{shape}-{kind}-write"]
            expected = y["reader.yml"].replace(b"contents: read", b"contents: write")
            need(write == {**y, "reader.yml": expected}, "one permission")
        if kind == "K":
            strict = inputs[f"{n}-{shape}-R-{permission}"]
            expected = y["source.yml"].replace(b"continue-on-error: true",
                                               b"continue-on-error: false")
            need(strict == {**y, "source.yml": expected}, "last upload")
    need(len(counts) == 4 and set(counts.values()) == {10}, "pairs")

    # These synthetic negative controls never replace a registered input.
    k = "10-chain-K-read"
    y = inputs[k]
    for file, old, new in (
        ("source.yml", b"name: report-1", b"name: sample"),
        ("source.yml", b"needs: report1", b"needs: build"),
        ("source.yml", b"if: always()", b"if: true"),
        ("reader.yml", b"'failure'", b"'success'"),
        ("reader.yml", b"contents: read", b"contents: write"),
        ("settings.json", b'"operation_outcome": true', b'"operation_outcome": false'),
    ):
        altered = y[file].replace(old, new, 1)
        need(altered != y[file], old)
        try:
            inspect(k, {**y, file: altered})
        except ValueError:
            continue
        raise ValueError(("missed change", file, old))
    print(len(inputs), "inputs,", sum(map(len, exact.values())), "generations,",
          len({encode(row) for row in exact.values()}), "different profiles")
    print("2560 exact bits and 320 common-initial answers checked")


if __name__ == "__main__":
    check()
