"""Recreate the four frozen, unconstrained synthetic models from Git inputs."""

import sys
from pathlib import Path
from types import SimpleNamespace

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v45"))
from scale import PIN, PINS, digest, grid, prepare, read, require, write


def build(binary, out):
    out.mkdir()
    grid.design(out / "source")
    plan = read(out / "source/plan.json")
    require(digest(out / "source/plan.json") == PIN, "plan")
    opts = SimpleNamespace(binary=binary, out=out, audit=False)
    pins = read(V / "v31/models.json")["per-edge-8"]
    for n in (1, 8, 16, 32):
        key = f"per-edge-{n}"
        base = out / "sources" / key / "free"
        q, _ = prepare(opts, base, n, False, plan)
        body = (
            (base / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join(f"  v16_{k} := {v};\n" for k, v in q.items())
        )
        for method in ("sat", "backward"):
            d = out / "first" / key / "free" / method
            d.mkdir(parents=True)
            (d / "q.smv").write_text(body)
            cmds = ["read_model -i q.smv"]
            if method == "sat":
                cmds += ["go_bmc"]
                op = "check_invar_bmc_inc -a zigzag -k 16"
            else:
                cmds = [
                    "set cone_of_influence",
                    *cmds,
                    "go",
                    "dynamic_var_ordering -e sift",
                ]
                op = "check_invar -s backward"
            for k in q:
                cmds += [
                    f"echo BEGIN_{k}_V16",
                    f'{op} -p "!v16_{k}"',
                    f"echo END_{k}_V16",
                ]
            (d / "commands").write_text("\n".join([*cmds, "quit", ""]))
            write(d / "row.json", {"terms": q})
            require(
                digest(d / "q.smv") == PINS[f"first/{key}/free/{method}"]["model"]
                and digest(d / "commands") == pins[method],
                "pinned replay",
            )
        print(key, digest(base / "model.smv"))


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
