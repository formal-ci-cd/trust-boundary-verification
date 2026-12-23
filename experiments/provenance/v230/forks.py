"""Change two assumptions on the existing Artifact controls. Offline synthetic data only."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v229"))
from endpoints229 import dump, inputs, load_index, need, parse, probe, read, run, sha
from panel import model, query

MODES = {
    "free": (False, False),
    "no_cancel": (True, False),
    "select": (False, True),
    "both": (True, True),
}


def prepare(text, m, r, no_cancel):
    raw = model(text, dict(r, no_cancel=no_cancel), query(m, r))
    original, spec = probe(raw, m)
    core = original.decode().partition("CTLSPEC FALSE;")[0]
    earlier = " & ".join(
        f"(pc_j{i} in {{done,failed,skipped,cancelled}})"
        for i, j in enumerate(m["ir"]["jobs"])
        if j["run"] == 0
    )
    need(earlier and "e230_" not in core, "binding")
    core += "DEFINE\n  e230_d := (e229_c & " + earlier + ");\n"
    spec.update(
        {
            "save": "AG !req165_save",
            "write": "AG !req165_write",
            "d": "AG !e230_d",
            "d_y": "AG !(e230_d & EF e229_y)",
            "d_z": "AG !(e230_d & EF e229_z)",
            "d_fork": "AG !((e230_d & EF e229_y) & EF e229_z)",
            "d_stuck": "AG !(e230_d & !(EF e229_end))",
            "c_to_d": "AG !(e229_c & EF e230_d)",
            "c_y_only": "AG !((e229_c & EF e229_y) & !(EF e229_z))",
            "c_z_only": "AG !((e229_c & EF e229_z) & !(EF e229_y))",
        }
    )
    return (
        core + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {x};\n" for x in spec.values())
    ).encode(), spec


def check_change(left, right):
    # Only an insertion of selection constraints is permitted.
    src = left.splitlines()
    i = 0
    extra = []
    for line in right.splitlines():
        if i < len(src) and src[i] == line:
            i += 1
        else:
            need(
                line.startswith("TRANS ")
                and " -> " in line
                and "choice_j" in line.partition(" -> ")[2],
                line[:140],
            )
            extra.append(line)
    need(i == len(src) and extra, "selection difference")
    return len(extra)


def one(base, d, b, k, r, previous, audit):
    src = base / "sample"
    files = inputs(src, k, r)
    with zipfile.ZipFile(base / "panel" / (k + ".zip")) as z:
        for name, data in files.items():
            need(data == z.read(name), k)
        smv = z.read("pair.smv").decode()
        m = read(z.read("pair.smv.map.json"))
        cmd = read(z.read("runs.json"))["build"]["cmd"]
        need(
            cmd[0] == str(b.resolve()) and cmd[-2:] == ["--output", "pair.smv"],
            "executable",
        )
        need(previous["base"] == sha(z.read("query.smv")), k)
        cmd = cmd[:-2] + ["--require-artifact-selection", *cmd[-2:]]
    path = d / (k + ".zip")
    commands = {
        mode: ["NuSMV", "-dynamic", "-df", "-ctt", "-dcx", mode + ".smv"]
        for mode in MODES
    }
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for name, data in files.items():
                (wd / name).write_bytes(data)
            runs = {"build": run(cmd, wd, "build")}
            need(runs["build"]["code"] == 0, "compile")
            sel = (wd / "pair.smv").read_text()
            ms = read((wd / "pair.smv.map.json").read_bytes())
            check_change(smv, sel)
            for mode, (noc, req) in MODES.items():
                text, _ = prepare(sel if req else smv, ms if req else m, r, noc)
                (wd / (mode + ".smv")).write_bytes(text)
                runs[mode] = run(commands[mode], wd, mode)
            dump(wd / "runs.json", runs)
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        need(len(z.namelist()) == len(set(z.namelist())) and not z.testzip(), "archive")
        runs = read(z.read("runs.json"))
        need(runs["build"]["cmd"] == cmd and runs["build"]["code"] == 0, "build")
        for name, data in files.items():
            need(data == z.read(name), name)
        sel = z.read("pair.smv").decode()
        ms = read(z.read("pair.smv.map.json"))
        result = {
            "extra": check_change(smv, sel),
            "selected": sha(sel.encode()),
            "modes": {},
        }
        for mode, (noc, req) in MODES.items():
            text, spec = prepare(sel if req else smv, ms if req else m, r, noc)
            need(
                text == z.read(mode + ".smv") and commands[mode] == runs[mode]["cmd"],
                mode,
            )
            log = z.read(mode + ".log")
            a = {
                "sha": sha(text),
                "log": sha(log),
                "ms": runs[mode]["ms"],
                "exit": runs[mode]["code"],
            }
            result["modes"][mode] = a
            try:
                need(a["exit"] == 0, "exit")
                answers, _ = parse(log.decode(), {"properties": spec})
            except (KeyError, ValueError) as ex:
                a["unknown"] = str(ex)
                continue
            a["answers"] = answers
            if not req and noc == r["no_cancel"]:
                need(
                    all(answers[key] == v for key, v in previous["answers"].items()),
                    "reference",
                )
    return result


def main(base, earlier, b, d, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    meta = read((base / "panel/meta.json").read_bytes())
    solver = Path(shutil.which("NuSMV"))

    def integrity():
        need(
            meta["binary"] == sha(b.read_bytes())
            and meta["solver"] == sha(solver.read_bytes()),
            "executables",
        )

    integrity()
    idx = load_index(base / "sample")
    old = read(earlier.read_bytes())
    need(
        len(old) == 925
        and old.keys() == {k for k, r in idx.items() if r["question"] == "external_pr"},
        "membership",
    )
    keys = sorted(old)
    if pilot:
        keys = keys[:15]
    if not audit:
        d.mkdir()

    def trial(k):
        return one(base, d, b, k, idx[k], old[k], audit)

    rows = {}
    with ThreadPoolExecutor(10) as pool:
        for k, v in zip(keys, pool.map(trial, keys), strict=True):
            rows[k] = v
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    integrity()
    need({p.stem for p in d.glob("*.zip")} == rows.keys(), "inventory")
    if not audit:
        dump(d / "results.json", rows)
    else:
        need(read((d / "results.json").read_bytes()) == rows, "replay")
    print(
        "settings",
        len(rows),
        "unknown",
        sum("unknown" in a for v in rows.values() for a in v["modes"].values()),
        flush=True,
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:5]), "--pilot" in sys.argv, "--audit" in sys.argv)
