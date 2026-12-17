"""Isolated invocation of the existing restricted-order search. Never verdicts."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v9"))
import witnesses
from cohorts import consistency


def main(src, d):
    m = json.loads((src / "model.smv.map.json").read_bytes())
    code = (src / "model.smv").read_text().split("\nCTLSPEC ")[0]
    plan = json.loads((d / "terms.json").read_bytes())
    observed = (
        consistency.probes(m, code)[0]
        + "\nDEFINE\n"
        + "".join(f"  v18_probe_{k} := {v};\n" for k, v in plan["terms"].items())
    )
    model, _, info = witnesses.reduce_model(observed, plan["order"])
    (d / "prefix.smv").write_text(model)
    (d / "reduction.json").write_text(json.dumps(info))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
