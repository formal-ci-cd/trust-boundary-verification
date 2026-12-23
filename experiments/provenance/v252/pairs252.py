"""Evaluate controlled map mix-ups only on generated demonstration models."""

import resource
import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v251"))
from check251 import (
    DENIED,
    build_cmd,
    dump,
    encode,
    generate,
    plan,
    read,
    require,
    run,
    sha,
    target,
)


def invoke(d, args, name, audit):
    if not audit:
        dump(d / (name + ".json"), run(args, d, name))
    c = read((d / (name + ".json")).read_bytes())
    require(c["cmd"] == args, "command")
    return c["code"], (d / (name + ".log")).read_bytes()


def experiment(home, b, k, role, r, audit):
    d = home / (k + "-" + role)
    if not audit:
        d.mkdir()
    y = generate(*r["args"])
    cfg = read(y["settings.json"])
    cfg["denied_artifact_route"] = target(r, role)
    y["settings.json"] = encode(cfg)
    for name, blob in y.items():
        if not audit:
            (d / name).write_bytes(blob)
        require((d / name).read_bytes() == blob, name)
    code, _ = invoke(d, build_cmd(b), "compile", audit)
    require(code == 0, "translation")
    return (d / "pair.smv").read_bytes(), (d / "pair.smv.map.json").read_bytes()


def check(d, b, raw, blob, flag, audit):
    if not audit:
        d.mkdir()
        (d / "a.smv").write_bytes(raw)
        (d / "a.smv.map.json").write_bytes(blob)
    require(
        (d / "a.smv").read_bytes() == raw
        and (d / "a.smv.map.json").read_bytes() == blob,
        "inputs",
    )
    log = d / "solver.txt"
    args = [str(b), "verify", "a.smv", "--timeout", "45", "--log", log.name]
    if flag == "focus":
        args += ["--ctl-decision", DENIED[1]]
    if flag == "bdd":
        args += ["--safety-only", "bdd-stages"]
    code, text = invoke(d, args, "verify", audit)
    out = {
        "exit": code,
        "log_created": log.exists(),
        "stdout": sha(text),
        "reachable": None,
    }
    if code == 0:
        rep = read(text)
        require(
            rep["status"].startswith("completed-") and rep["initial_states_nonempty"],
            "status",
        )
        if flag == "normal":
            [v] = [
                r["value"]
                for r in rep["properties"]
                if r["expression"] == "AG !denied_artifact_restored"
            ]
        else:
            v = rep["formula_value" if flag == "focus" else "property_value"]
        require(type(v) is bool and log.is_file(), "verdict")
        out["reachable"] = not v
    else:
        out["diagnostic"] = text.decode(errors="replace")[:160]
    return out


def main(dest, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    if not audit:
        dest.mkdir()
    ref = plan()
    rows = {}
    for k in ["0101000", "1101000"]:
        r = ref[k]
        original, actual = [
            experiment(dest, b, k, t, r, audit) for t in ["position", "id"]
        ]
        require(
            original[0] != actual[0]
            and read(original[1])["properties"] == read(actual[1])["properties"],
            "contrast",
        )
        for mode in ["normal", "focus", "bdd"]:
            for tag, model, sidecar in [
                ("index", original[0], original[1]),
                ("id", actual[0], actual[1]),
                ("mixed", original[0], actual[1]),
                ("reverse", actual[0], original[1]),
            ]:
                name = k + "-" + mode + "-" + tag
                obs = check(dest / name, b, model, sidecar, mode, audit)
                want = (
                    None
                    if tag in ("mixed", "reverse")
                    else r["position" if tag == "index" else "intended"][1]
                )
                obs["expected"] = want
                obs["ok"] = obs["reachable"] == want and (
                    want is not None
                    or (
                        obs["exit"] != 0
                        and not obs["log_created"]
                        and "denied_artifact_route" in obs["diagnostic"]
                    )
                )
                rows[name] = obs
    out = {
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "rows": rows,
    }
    if not audit:
        dump(dest / "results.json", out)
    require(read((dest / "results.json").read_bytes()) == out, "replay")
    print(
        "cases",
        len(rows),
        "expected",
        sum(v["ok"] for v in rows.values()),
        "unexpected decisions",
        sum(
            v["reachable"] is not None and v["expected"] is None for v in rows.values()
        ),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
