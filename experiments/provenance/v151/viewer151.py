"""Render only the verified synthetic archive. No workflow execution or external resources."""

from pathlib import Path
import json, sys, io, csv, zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v145"))
from contrast145 import load, profile, require


def generate(path):
    cases, pairs = load(path)
    require(
        profile(cases, pairs)
        == json.loads((HERE.parent / "v145/summary.json").read_text()),
        "expected contrasts",
    )
    with zipfile.ZipFile(path) as archive:
        data = {
            k: archive.read(k).decode()
            for k in archive.namelist()
            if k.startswith("inputs/")
        }
        raw = csv.DictReader(io.StringIO(archive.read("runs.csv").decode("utf-8-sig")))
        trials = {}
        for row in raw:
            tests = trials.setdefault(row["observation"], [])
            tests.append(row["original"])
    docs = {
        r["pair"]: dict(
            id=r["pair"],
            media=r["media"],
            source=r["source"],
            reader=r["reader"],
            flag=r["placed"],
            write=r["write"],
            why=r["placement_variation"],
            items=[],
        )
        for r in pairs
    }
    for r in cases:
        args = json.loads(r["options"])
        target = "単一対象"
        if "--trace-lineage" in args:
            obj = args[args.index("--trace-lineage") + 1]
            j, s = args[args.index("--lineage-receipt") + 1].split(":")
            target = f"{obj.split(':')[0]} → j{j} s{s}"
        code = "".join(r[k] for k in ("origin", "saved", "placed", "write"))
        require(code in {"0000", "1000", "1100", "1110", "1111"}, "ordered outcomes")
        doc = docs[r["pair"]]
        doc["items"].append(
            [
                r["observation"],
                r["settings"],
                target,
                code,
                r["generator"],
                args,
                r["smv_sha256"],
                r["map_sha256"],
                trials[r["observation"]],
            ]
        )
    items = list(docs.values())
    for p in items:
        require(
            len(p["items"]) > 0 and len({i[4] for i in p["items"]}) == 1, "generator"
        )
        p["items"].sort(key=lambda i: i[3], reverse=True)
    payload = json.dumps(
        dict(pairs=items, files=data), ensure_ascii=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    template = HERE.joinpath("viewer.html").read_text()
    require(template.count("_DATA151_") == 1, "embedded data")
    return template.replace("_DATA151_", payload)


if __name__ == "__main__":
    page = generate(Path(sys.argv[1]))
    with Path(sys.argv[2]).open("x", encoding="utf-8") as target:
        target.write(page)
