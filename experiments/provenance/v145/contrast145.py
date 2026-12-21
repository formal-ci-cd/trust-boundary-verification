"""Within-pair execution-setting contrasts. The archive is verified before parsing any record."""

import csv, io, json, hashlib, zipfile, sys, itertools
from collections import defaultdict, Counter
from pathlib import Path


def require(ok, tag):
    if not ok:
        raise ValueError(tag)


def load(archive):
    index = json.loads(
        Path(__file__).resolve().parents[1].joinpath("v144/summary.json").read_bytes()
    )
    require(
        hashlib.sha256(archive.read_bytes()).hexdigest() == index["zip_sha256"],
        "archive",
    )
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read("manifest.json"))
        require(
            len(set(z.namelist())) == len(z.namelist())
            and set(manifest) == set(z.namelist()) - {"manifest.json"},
            "files",
        )
        for path, hashval in manifest.items():
            require(hashlib.sha256(z.read(path)).hexdigest() == hashval, "member")

        def rows(name):
            return list(
                csv.DictReader(io.StringIO(z.read(name + ".csv").decode("utf-8-sig")))
            )

        cases = rows("observations")
        pairs = rows("pairs")
        aliases = rows("runs")
        require(
            len(cases) == index["observations"]
            and len(aliases) == index["runs"]
            and len(pairs) == index["pairs"],
            "n",
        )
        ident = {t["observation"]: t for t in cases}
        require(
            len(ident) == len(cases)
            and ident.keys() == {x["observation"] for x in aliases},
            "ids",
        )
        require(len({t["original"] for t in aliases}) == len(aliases), "runs")
        for t in cases:
            t["cfg"] = json.loads(z.read(t["settings"]))
        return cases, pairs


def isolate(s):
    cfg = json.loads(json.dumps(s))
    a, b = cfg["runs"]
    values = (a.pop("event"), a.pop("fork"), b.pop("workflow_present"))
    return cfg, values


def profile(cases, pairs):
    stages = ["origin", "saved", "placed", "write"]
    records = defaultdict(list)
    for x in cases:
        records[x["source"], x["reader"], x["options"]].append(x)
    panel = {}
    bykind = defaultdict(set)
    changed = set()
    examples = {}
    for group in records.values():
        for r, t in itertools.combinations(group, 2):
            a, av = isolate(r["cfg"])
            b, bv = isolate(t["cfg"])
            require(a == b, "uncontrolled")
            diff = [i for i in range(3) if av[i] != bv[i]]
            require(diff, "duplicate")
            if r["placed"] != t["placed"]:
                changed.add(r["pair"])
            if len(diff) != 1:
                continue
            i = diff[0]
            flag = ["pull_request", "fork", "workflow_present"][i]
            left, right = (r, t) if av[i] in ("push", False) else (t, r)
            stats = panel.setdefault(flag, Counter())
            stats["comparisons"] += 1
            bykind[flag, "total"].add(r["pair"])
            for k in stages:
                if left[k] == right[k]:
                    continue
                stats[k + "_gain" if left[k] == "0" else k + "_loss"] += 1
                bykind[flag, k].add(r["pair"])
                if k == "placed":
                    examples.setdefault(
                        flag,
                        dict(
                            before=left["observation"],
                            after=right["observation"],
                            pair=r["pair"],
                        ),
                    )
    expected = {x["pair"] for x in pairs if "settings" in x["placement_variation"]}
    require(changed == expected, "coverage")
    for flag in panel:
        for k in ["total", *stages]:
            panel[flag][k + "_distinct_pairs"] = len(bykind[flag, k])
    covered = set().union(*(bykind[k, "placed"] for k in panel))
    return dict(
        groups=panel,
        examples=examples,
        any_settings_flip=len(changed),
        single_setting_flip=len(covered),
        only_joint=len(changed - covered),
    )


if __name__ == "__main__":
    result = profile(*load(Path(sys.argv[1])))
    print(json.dumps(result, indent=2, sort_keys=True))
