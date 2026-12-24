"""Hold file selection and job behavior fixed; vary deletion success and atomicity."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v313"))
from test313 import LOCK, check, data, dump, encode, need, one, read, score, sha

MODES = {"atomic": False, "split": True}
RULE = b"TRANS artifact_delete_j1_s1\n"


def trial(d, b, audit, record):
    k, src, r = record
    out = []
    for tag, split in MODES.items():
        base = None
        for fixed in (False, True):
            cfg = read(src["settings.json"])
            if split:
                cfg["split_artifact_overwrite"] = True
            if fixed:
                cfg["assume_overwrite_delete"] = True
            files = {**src, "settings.json": encode(cfg)}
            if not fixed and not split:
                need(files == src, k)
            row = {**r, "hashes": {n: sha(raw) for n, raw in files.items()}}
            key = f"{tag}-{int(fixed)}-{k}"
            rec = one(d, b, audit, (key, files, row))
            with ZipFile(d / (key + ".zip")) as z:
                m = read(z.read("pair.smv.map.json"))
                model = z.read("pair.smv")
            need(
                m.get("assume_overwrite_delete", False) is fixed
                and m.get("split_artifact_overwrite", False) is split,
                key,
            )
            if fixed:
                need(model.count(RULE) == 1 and model.replace(RULE, b"") == base, key)
            else:
                base = model
            out.append([k, *rec[1:]])
    return out


def summarize(obj):
    need(obj["pin"] == LOCK["sensitivity"][0], "input")
    ref = read((V / "v313/sensitivity.json").read_bytes())
    need(obj["tools"][1] == ref["tools"][1], "solver")
    need(
        obj["rows"].keys() == {"atomic-0", "atomic-1", "split-0", "split-1"}, "variants"
    )
    for mode, rows in sorted(obj["rows"].items()):
        stats = score("sensitivity", rows)
        print(mode, stats["count"], stats["differences"], len(stats["unknown"]))
    for tag in MODES:
        a, b = (obj["rows"][f"{tag}-{i}"] for i in range(2))
        for free, required in zip(a, b, strict=True):
            k, x = free[:2]
            j, y = required[:2]
            need(k == j, "row")
            if x is None or y is None:
                continue
            need(all(i >= l for i, l in zip(x, y, strict=True)), k)
    prior = {k: v for k, v, *_ in ref["rows"]}
    need(prior == {k: v for k, v, *_ in obj["rows"]["atomic-0"]}, "baseline")


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()

    def stamp():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    with ThreadPoolExecutor(6) as pool:
        futures = [pool.submit(trial, d, b, audit, t) for t in data("sensitivity")]
        result = [f.result() for f in futures]
    need(stamp() == tools and len(list(d.glob("*.zip"))) == 96, "inventory")
    obj = {
        "pin": LOCK["sensitivity"][0],
        "tools": tools,
        "rows": {
            f"{k}-{i}": [r[2 * int(v) + i] for r in result]
            for k, v in MODES.items()
            for i in range(2)
        },
    }
    if not audit:
        dump(d / "results.json", obj)
    need(obj == read((d / "results.json").read_bytes()), "archive")
    summarize(obj)


if __name__ == "__main__":
    check()
    if len(sys.argv) == 1:
        summarize(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
