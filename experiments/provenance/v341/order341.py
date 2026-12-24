"""Read only. Count names in the actual ordering files and retain nonfinite log evidence."""

import json
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path


def need(ok, k):
    if not ok:
        raise ValueError(k)


def record(directory, ref):
    order = (directory / "byjob.ord").read_bytes()
    probe = (directory / "size.smv").read_bytes()
    body, marker, tail = probe.partition(b"CTLSPEC FALSE;\n")
    need(marker and not tail and b"CTLSPEC" not in body, "probe")
    names = order.decode().splitlines()
    model = body.decode()
    [sections] = re.findall(
        r"^FROZENVAR\n(.*?)^IVAR\n(.*?)^VAR\n(.*?)^DEFINE\n",
        model,
        re.MULTILINE | re.DOTALL,
    )
    kinds = {
        name: kind
        for kind, chunk in zip(("frozen", "input", "state"), sections, strict=True)
        for name in re.findall(r"^  (\w+) : ", chunk, re.MULTILINE)
    }
    need(
        len(names) == len(set(names))
        and all(re.fullmatch(r"\w+(?:\.\d+)?", n) for n in names),
        "bits",
    )
    counts = Counter(kinds[n.partition(".")[0]] for n in names)
    order_hash = sha256(order).hexdigest()
    need(ref["order"] in (order_hash, None), "order")
    return {
        "bits": dict(counts),
        "order": order_hash,
        "probe": sha256(probe).hexdigest(),
        "core": sha256(body).hexdigest(),
    }


def detail(directory):
    raw = (directory / "count.log").read_bytes()
    meta = json.loads((directory / "run.json").read_bytes())
    need(meta["log"] == sha256(raw).hexdigest(), "run")
    observed = {"log": meta["log"]}
    if meta["exit"] or meta["timeout"]:
        return observed
    lines = raw.decode().splitlines()
    if "reachable states: inf (2^inf) out of inf (2^inf)" in lines:
        need(
            sum(l.startswith("reachable states:") for l in lines) == 1,
            "multiple reports",
        )
        need(any("No deadlock state exists" in l for l in lines), "total")
        need(
            [l.split() for l in lines if l.startswith("-- specification")]
            == [["--", "specification", "FALSE", "is", "false"]],
            "initial",
        )
        need(
            not re.search(
                rb"\b(error|undefined|fatal|aborting|failure|out of memory)\b",
                raw,
                re.IGNORECASE,
            ),
            "execution",
        )
        [diameter] = [l for l in lines if l.startswith("system diameter:")]
        need(re.fullmatch(r"system diameter: *\d+", diameter), "diameter")
        observed["diameter"] = int(diameter.partition(":")[2])
        observed["readout"] = "inf (2^inf) out of inf (2^inf)"
    return observed


def collect(root, forecast, orders_only=False):
    rows = {}
    for k, r in forecast["rows"].items():
        d = root / r["pool"] / k
        entry = record(d, r)
        if not orders_only:
            entry.update(detail(d))
        rows[k] = entry
    return rows


if __name__ == "__main__":
    d = Path(sys.argv[1])
    plan = json.loads(Path(sys.argv[2]).read_bytes())
    print(
        json.dumps(collect(d, plan, "--orders" in sys.argv), sort_keys=True, indent=2)
    )
