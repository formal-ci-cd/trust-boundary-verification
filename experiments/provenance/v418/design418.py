"""Four sender arrangements. Compare an existential union with earlier and later shared points."""

import json
import sys
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v411"))
from design411 import FORMS, encode, inputs, sha

NAMES = [
    "gain",
    "plain",
    "shared_initial",
    "shared_save",
    "shared_send",
    "write_receipt",
    "restored",
    "missing",
    "three",
]
VALUES = {"0": (False,), "1": (True,), "u": (False, True)}


def forecast(form, rights, sender, default, token):
    # Explicit permission or repository fallback. This private fixture fixes an external fork.
    dest = rights[:1] if form == "before" else rights
    by_config = set()
    for d, t in product(VALUES[default], VALUES[token]):
        writer = t and (d if sender == "d" else sender == "w")
        by_config.add(tuple(sorted({c == "w" and not writer for c in dest})))
    gain = any(True in v for v in by_config)
    plain = any(False in v for v in by_config)
    initial = any(len(v) == 2 for v in by_config)
    saved = initial and form in ("free", "after")
    return dict(
        zip(
            NAMES,
            map(
                int,
                (gain, plain, initial, saved, False, "w" in dest, True, True, saved),
            ),
            strict=True,
        )
    )


def source(form, rights, sender, default, token):
    y = inputs(form, 0, rights, True)
    orig = b"permissions: {contents: read}\n"
    s = y["source.yml"]
    if s.count(orig) != 1:
        raise ValueError("sender")
    y["source.yml"] = s.replace(
        orig, {"r": orig, "w": orig.replace(b"read", b"write"), "d": b""}[sender]
    )
    cfg = json.loads(y["settings.json"])
    if cfg["repository_visibility"] != "private" or cfg["runs"][0]["fork"] is not True:
        raise ValueError("fork")
    cfg["classify_receipts"] = True
    for tag, level in (
        ("repository_default_write", default),
        ("send_write_tokens", token),
    ):
        if level == "u":
            del cfg[tag]
        else:
            cfg[tag] = level == "1"
    y["settings.json"] = encode(cfg)
    return y


def settings():
    return product(FORMS, ("rr", "rw", "wr", "ww"), "rwd", VALUES, VALUES)


def key(a):
    return "-".join(a)


def assignments(a):
    f, p, s, d, t = a
    return [
        key((f, p, s, str(int(x)), str(int(y))))
        for x, y in product(VALUES[d], VALUES[t])
    ]


def registration():
    return {
        key(a): [
            {n: sha(v) for n, v in source(*a).items()},
            forecast(*a),
            assignments(a),
        ]
        for a in settings()
    }


def group(v):
    if not (v["gain"] and v["plain"]):
        return "single"
    if not v["shared_initial"]:
        return "different_settings"
    if not v["shared_save"]:
        return "before_save"
    if not v["shared_send"]:
        return "after_save"
    return "after_send"


PILOT = {
    key((form, rights, sw, "u", "u"))
    for form in FORMS
    for rights, sw in [("rw", "d"), ("ww", "w"), ("rr", "r")]
} | {key(("after", "rw", "d", d, t)) for d, t in product("01", repeat=2)}
if __name__ == "__main__":
    print(encode(registration()).decode(), end="")
