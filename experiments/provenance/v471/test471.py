"""Small controls only. Do not compute the full prediction panel here."""

from forecast471 import forecasts, predict
from inputs471 import PILOT_IDS, TOTAL, VARIANTS, at, index, inputs, key, old
from forecast468 import predict as prior


def need(ok, context):
    if not ok:
        raise ValueError(context)


def control(base):
    original = old.inputs(*old.at(base))
    rows = []
    for reader, token in VARIANTS:
        args = base, reader, token
        i = index(*args)
        need(at(i) == args and key(*args) == f"{base:06d}-{reader}-{token}", args)
        files = inputs(*args)
        need(files["source.yml"] == original["source.yml"], "source")
        changes = [(a, b) for a, b in zip(original["reader.yml"].splitlines(True),
                                           files["reader.yml"].splitlines(True), strict=True)
                   if a != b]
        expected = [] if reader == "SFrw" else [
            (b"    permissions: {actions: read, contents: read}\n",
             b"    permissions: {actions: read, contents: write}\n"),
            (b"    permissions: {actions: read, contents: write}\n",
             b"    permissions: {actions: read, contents: read}\n"),
        ]
        need(changes == expected, "permissions only")
        cfg = files["settings.json"]
        if token == "1":
            need(cfg.count(b'"send_write_tokens":true,') == 1, "token")
            cfg = cfg.replace(b'"send_write_tokens":true,', b"")
        need(cfg == original["settings.json"], "scenario bytes")
        bits = predict(*args)
        need(len(bits) == 75 and list(forecasts(i, i + 1)) == [(i, bits)], args)
        rows.append(bits)
    original_bits = prior(*old.at(base))
    for unspecified, granted in ((original_bits, rows[1]), (rows[0], rows[2])):
        need(unspecified[:2] == granted[:2], "same receivers")
        need(int(granted, 2) & ~int(unspecified, 2) == 0, "initial-state subset")
        for offset in (3, 39):
            need(unspecified[offset:offset + 18] == granted[offset:offset + 18],
                 "a/c cannot write")
    return rows


def check():
    need(TOTAL == 208512 and at(0) == (0, "SFwr", "u")
         and at(TOTAL - 1) == (139006, "SFwr", "1"), "range")
    need(len(PILOT_IDS) == len(set(PILOT_IDS)) == 366 and
         {old.at(at(i)[0])[:-1] for i in PILOT_IDS} ==
         {old.at(j)[:-1] for j in old.PILOT_IDS}, "pilot senders")
    for i in PILOT_IDS:
        need(index(*at(i)) == i, i)
    for bad in ((1, "SFwr", "1"), (0, "SFrw", "u"), (old.TOTAL, "SFwr", "u")):
        try:
            index(*bad)
        except ValueError:
            continue
        raise ValueError(bad)
    for base in (0, 248, 139006):
        control(base)
    # d saves, c collides. b and a skip. d already writes when tokens are granted.
    reverse = old.index(old.graph_mask(zip("dcb", "cba")), "NNNN", "0", "1", "0", "SFrw")
    rows = control(reverse)
    need(rows == [head + "0" * 54 + "001000000010000000" for head in ("100", "110", "100")],
         "reverse chain")
    # On a successful forward chain the last writer is d.
    forward = old.index(old.graph_mask(zip("abc", "bcd")), "RRRR", "0", "1", "0", "SFrw")
    u, _, granted = control(forward)
    need(u[:3] == "111" and granted[:3] == "110" and u[-18:] == "011000000110000000"
         and granted[-18:] == "001000000010000000", "forward chain")
    print("5 sender fixtures, 15 additional rows, byte controls and index checks passed")


if __name__ == "__main__":
    check()
