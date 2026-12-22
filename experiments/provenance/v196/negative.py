"""Reject altered copies of a witness. The originals stay unchanged."""

import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from paths196 import check, frames, need, preserves
from replay196 import complete_log, read


def altered(raw, variable, value):
    node = ET.fromstring(raw)
    state = node.find("node/state")
    item = state.find(f"value[@variable='{variable}']")
    need(item is not None, variable)
    if value is None:
        state.remove(item)
    else:
        item.text = value
    return ET.tostring(node)


def reject(func, *a):
    try:
        func(*a)
    except ValueError:
        return
    raise AssertionError(func)


def main(d):
    k = "006-both-reader"
    m = read(d / "base" / k / "pair.smv.map.json")
    with zipfile.ZipFile(d / "replay" / (k + ".zip")) as z:
        a = z.read("seed-full.xml")
        b = z.read("alt-full.xml")
        p = z.read("seed.xml")
        log = z.read("alt.log").decode()
    n = check(a, b, m)["length"]
    complete_log(log, n)
    reject(check, a, a, m)
    reject(check, a, altered(b, "pc_j0", "s0"), m)
    reject(frames, altered(a, "object_0", None), m, True)
    reject(
        preserves, frames(altered(p, "object_0", "TRUE"), m, False), frames(a, m, True)
    )
    reject(complete_log, log.replace("completed successfully", "failed"), n)
    reject(complete_log, log.replace("13 steps", "113 steps"), n)
    print("six modified inputs rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
