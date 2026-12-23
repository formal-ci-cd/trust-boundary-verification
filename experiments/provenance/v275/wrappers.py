"""Compare direct and two private namespaces with the same controlled step effects."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v254"), str(V / "v248")]
from check248 import DENIED, dump, parse, read, run
from utility import encode, plan, require, scenario, sha

PIN = "24af832c184637042f7cb589e2d362825ec2e90f480359730070845e335f0d45"


def wrap(y, mode):
    result = {}
    manifest = {}
    for name in ("build.yml", "collect.yml"):
        lines = y[name].decode().splitlines(keepends=True)
        new = []
        while lines:
            line = lines.pop(0)
            if not line.startswith("      - id: "):
                new.append(line)
                continue
            block = []
            while lines and lines[0].startswith("        "):
                block.append(lines.pop(0)[2:])
            require(block and block[0].startswith("      uses: actions/"), "action")
            if mode == "direct":
                new.append("      - " + block[0].strip() + "\n")
                new.extend("  " + s for s in block[1:])
            else:
                i = len(manifest)
                ref = f"lab/wrap-{i}@v1"
                filename = f"action{i}.yml"
                header = "name: Private\ndescription: fixture\nruns:\n  using: composite\n  steps:\n"
                steps = (
                    "    - " + block[0].strip() + "\n" + "".join(block[1:])
                    if mode == "anonymous"
                    else "    - id: local_site\n" + "".join(block)
                )
                result[filename] = (header + steps).encode()
                manifest[ref] = {"path": filename, "sha256": sha(result[filename])}
                new.append(f"      - uses: {ref}\n")
        result[name] = "".join(new).encode()
    cfg = read(y["settings.json"])
    cfg["denied_artifact_route"].update(from_step=1, to_step=0)
    result["settings.json"] = encode(cfg)
    if manifest:
        require(len(manifest) == 3, "placements")
        result["manifest.json"] = encode(manifest)
    return result


def trial(d, b, files, mode, audit):
    args = [
        str(b),
        "compile",
        "build.yml",
        "collect.yml",
        "--scenario",
        "settings.json",
        "--output",
        "case.smv",
    ]
    if mode != "direct":
        args.extend(["--composite-sources", "manifest.json"])
    cmd = ["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"]
    if not audit:
        d.mkdir()
        for name, data in files.items():
            (d / name).write_bytes(data)
        dump(d / "compile.json", run(args, d, "compile"))
    record = read((d / "compile.json").read_bytes())
    require(
        record["cmd"] == args
        and all((d / n).read_bytes() == v for n, v in files.items()),
        "inputs",
    )
    if record["code"]:
        return {"rejected": (d / "compile.log").read_text()[:200]}
    m = read((d / "case.smv.map.json").read_bytes())
    raw = (d / "case.smv").read_bytes()
    bind = m["run_pair"]["denied_artifact_route"]
    for key in ("source", "receiver"):
        require((".runs.steps[0]" in bind[key]) == (mode != "direct"), "position")
    require(
        all(s["id"] != "local_site" for job in m["ir"]["jobs"] for s in job["steps"]),
        "private id",
    )
    require(
        [e["code"] for e in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    h, sep, t = raw.partition(b"CTLSPEC NAME ")
    require(sep and all(s.startswith(sep) for s in (sep + t).splitlines()), "core")
    labels = {a: m["properties"][a] for a in DENIED}
    data = (
        h
        + b"CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {s};\n" for s in labels.values()).encode()
    )
    if not audit:
        (d / "probe.smv").write_bytes(data)
        dump(d / "run.json", run(cmd, d, "query"))
    r = read((d / "run.json").read_bytes())
    require(
        r["cmd"] == cmd and (d / "probe.smv").read_bytes() == data and not r["code"],
        "solver",
    )
    log = (d / "query.log").read_bytes()
    ans, _ = parse(log.decode(), {"properties": labels})
    return {
        "model": sha(raw),
        "log": sha(log),
        "bits": "".join(str(int(ans[t])) for t in DENIED),
    }


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = plan()
    require(sha(encode(ref)) == PIN, "fixtures")
    if not audit:
        d.mkdir()

    def one(k):
        y = scenario(*ref[k]["args"])
        require({n: sha(z) for n, z in y.items()} == ref[k]["sha"], k)
        return {
            mode: trial(d / (k + "-" + mode), b, wrap(y, mode), mode, audit)
            for mode in ("direct", "anonymous", "named")
        }

    with ThreadPoolExecutor(5) as pool:
        rows = dict(zip(ref, pool.map(one, ref), strict=True))
    out = {
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "pin": PIN,
        "rows": rows,
    }
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "archive")
    for mode in ("direct", "anonymous", "named"):
        print(
            mode,
            "rejected",
            sum("rejected" in r[mode] for r in rows.values()),
            "matched",
            sum(
                "bits" in r[mode] and r[mode]["bits"] == r["direct"]["bits"]
                for r in rows.values()
            ),
            "identical",
            sum(
                "model" in r[mode] and r[mode]["model"] == r["direct"]["model"]
                for r in rows.values()
            ),
        )
    for k, r in rows.items():
        e = ref[k]["expected"]
        require(
            r["direct"]["bits"][:3]
            == "".join(str(int(e[t])) for t in ("saved", "denied", "privileged")),
            k,
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
