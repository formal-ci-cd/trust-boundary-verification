"""Post hoc receiver and sender-token controls, retaining the v468 SFrw base index."""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v468"))
import inputs468 as old
from inputs468 import encode, sha

VARIANTS = (("SFwr", "u"), ("SFrw", "1"), ("SFwr", "1"))
if old.READERS != ("SFrw", "AFrw") or old.TOTAL != 139008:
    raise ValueError("v468 index layout changed")
TOTAL = old.TOTAL // 2 * len(VARIANTS)


def at(i):
    if type(i) is not int or not 0 <= i < TOTAL:
        raise IndexError(i)
    pos, variant = divmod(i, 3)
    return 2 * pos, *VARIANTS[variant]


def index(base, reader, token):
    if type(base) is not int or not 0 <= base < old.TOTAL or base % 2:
        raise ValueError(("not a v468 SFrw index", base))
    return base // 2 * 3 + VARIANTS.index((reader, token))


def key(base, reader, token):
    index(base, reader, token)
    return f"{base:06d}-{reader}-{token}"


PILOT_IDS = tuple(sorted({index(i - i % 2, r, t) for i in old.PILOT_IDS for r, t in VARIANTS}))


def inputs(base, reader, token):
    index(base, reader, token)
    args = old.at(base)
    if args[-1] != "SFrw":
        raise ValueError(("wrong base", base))
    files = old.inputs(*args)
    if reader == "SFwr":
        before, marker, after = files["reader.yml"].partition(b"  receive1:\n")
        if not marker or before.count(b"contents: read") != 1 or after.count(b"contents: write") != 1:
            raise ValueError("receiver layout")
        files["reader.yml"] = (before.replace(b"contents: read", b"contents: write")
                               + marker + after.replace(b"contents: write", b"contents: read"))
    if token == "1":
        cfg = json.loads(files["settings.json"])
        if "send_write_tokens" in cfg or encode(cfg) != files["settings.json"]:
            raise ValueError("scenario layout")
        cfg["send_write_tokens"] = True
        files["settings.json"] = encode(cfg)
    return files
