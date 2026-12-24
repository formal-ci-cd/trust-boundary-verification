"""Bind a closed synthetic trial to fresh compiler outputs before projection.

This entry point accepts source bytes, not arbitrary compiled SMV or user-supplied CTL.
Its caller still has to justify the semantic restrictions of the barrier projection.
"""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v328")]
from barrier328 import project, queries
from scale316 import dump, read, require, run, sha

INPUTS = ("source.yml", "reader.yml", "settings.json")
OUTPUTS = ("pair.smv", "pair.smv.map.json")


class Mismatch(ValueError):
    pass


def verify_item(name, want, actual):
    if want != actual:
        raise Mismatch(name)


def load_inputs(directory):
    return {name: (directory / name).read_bytes() for name in INPUTS}


def load_outputs(directory):
    return tuple((directory / name).read_bytes() for name in OUTPUTS)


def compile_check(path, b, pin, inputs, hashes, original, audit=False):
    verify_item("binary", pin, sha(b.read_bytes()))
    verify_item("inventory", set(INPUTS), set(inputs))
    verify_item("registration", hashes, {k: sha(v) for k, v in inputs.items()})
    # Duplicate fields are not allowed, even if a downstream JSON reader tolerates them.
    read(inputs["settings.json"])
    cmd = [
        str(b.resolve()),
        "compile",
        *INPUTS[:2],
        "--scenario",
        INPUTS[-1],
        "--no-job-limit",
        "--output",
        OUTPUTS[0],
    ]
    if not audit:
        path.mkdir()
        for name, blob in inputs.items():
            with (path / name).open("xb") as stream:
                stream.write(blob)
        dump(path / "build.json", run(cmd, path, "compile"))
    rec = read((path / "build.json").read_bytes())
    verify_item("build", (cmd, 0), (rec["cmd"], rec["code"]))
    verify_item("binary", pin, sha(b.read_bytes()))
    verify_item("inputs", inputs, load_inputs(path))
    fresh = load_outputs(path)
    for label, want, blob in zip(OUTPUTS, original, fresh, strict=True):
        verify_item(label, want, blob)
    return fresh


def checked(path, b, pin, inputs, hashes, original, audit=False):
    # Keep one immutable copy of every source. Never reread a caller-supplied
    # scenario or accept precomputed propositions from a different build.
    y = {k: bytes(v) for k, v in inputs.items()}
    model, mapping = compile_check(path, b, pin, y, hashes, original, audit)
    cfg = read(y["settings.json"])
    m = read(mapping)
    props = queries(m)
    for name in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[name] = m["properties"][name]
    require(len(props) == 29, "all queries")
    full, reduced, stats = project(m, cfg, model, props)
    return full, reduced, stats, m, props
