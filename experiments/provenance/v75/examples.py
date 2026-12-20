"""Select illustrative synthetic inputs by frozen label and copy only trial evidence."""

from pathlib import Path
import sys
from check import require, read, sha, store
from evaluate import emit


def main(d):
    folder = d / "examples"
    folder.mkdir(exist_ok=True)
    out = {}
    for label, family, pair, forms in [
        ("name", "fixed", "blue-red", ["concrete", "sym"]),
        ("two", "independent", "blue-blue", ["concrete", "sym"]),
        ("two-unequal", "independent", "blue-red", ["concrete", "sym"]),
        ("cache", "prefix", "blue-red", ["concrete", "sym"]),
        ("read", "observer", "blue-red", ["base", "extra", "off"]),
    ]:
        for form in forms:
            medium = "cache" if family == "prefix" else "artifact"
            typ = (
                "full"
                if family == "observer"
                else "fixed"
                if family == "prefix"
                else family
            )
            flow = ("off" if form == "off" else "free") if typ == "full" else "direct"
            variant = "concrete" if form == "concrete" else "sym"
            end = "-prefix" if family == "prefix" else ""
            name = (
                f"{medium}-step-{typ}-pr-contents-keep-{flow}-ok-{pair}-{variant}{end}"
            )
            root, src = (
                ("disjoint", "negative")
                if family == "prefix"
                else ("extended", "follow")
                if form in ["extra", "off"]
                else ("grid75", "input75")
            )
            table = read(d / root / "results.json")
            k = table["owners"][name]
            rec = table["rows"][k]
            trial = d / root / k
            plan = read(d / src / "plan.json")[name]
            require(sha(trial / "input.yml") == plan["sha"], "input")
            h = label + "-" + form
            example = folder / (h + ".yml")
            if not example.exists():
                example.write_bytes((trial / "input.yml").read_bytes())
            require(sha(example) == plan["sha"], "copy")
            obs = rec["sat"]
            require(
                obs == rec["backward"] and obs["initial"] == obs["saved"] == "reach",
                "observed",
            )
            record = read(trial / (rec["status"] + ".json"))
            require(sha(trial / (rec["status"] + ".smv")) == rec["model"], "model")
            out[h] = dict(
                example=example.name,
                key=name,
                invocation=k,
                source=sha(example),
                model=rec["model"],
                args=record["args"],
                transfer=obs["transfer"],
                l2=obs.get("l2", "unexpressible"),
                reference=plan["expected"]["l2"],
                sat=sha(trial / "sat/result.log"),
                bdd=sha(trial / "backward/result.log"),
            )
    for label in ("name", "two"):
        require(
            out[label + "-concrete"]["l2"] == "reach"
            and out[label + "-sym"]["transfer"] == "unreachable",
            "alias example",
        )
    require(
        out["two-sym"]["source"] == out["two-unequal-sym"]["source"]
        and out["two-unequal-concrete"]["transfer"] == "unreachable",
        "contrast",
    )
    require(
        out["cache-concrete"]["transfer"] == "unreachable"
        and out["cache-sym"]["l2"] == "reach",
        "cache example",
    )
    require(
        out["read-base"]["l2"] == "unexpressible"
        and out["read-extra"]["l2"] == "reach"
        and out["read-off"]["l2"] == "unreachable",
        "observer",
    )
    emit(folder / "index.json", out)
    print(len(out))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
