"""Check that changing the domain order cannot turn an empty or non-total case into true."""

import json
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path


def check(dest, b, condition, expect, static, forward):
    case_id = f"{condition[:5]}-{static}-{forward}-" + str(expect)
    d = dest / case_id
    d.mkdir()
    (d / "test.smv").write_text(f"""MODULE main
VAR z : boolean;
ASSIGN
  init(z) := FALSE;
  next(z) := {{TRUE, FALSE}};
CTLSPEC NAME a := AG !z;
{condition}
""")
    (d / "test.smv.map.json").write_text(
        json.dumps({"properties": {"a": "AG !z"}, "ir": {"diagnostics": []}})
    )
    args = [
        str(b),
        "verify",
        "test.smv",
        "--log",
        "out.log",
        "--timeout",
        "30",
        "--ctl-decision",
        "a",
    ]
    if static:
        args.append("--ctl-static-domain")
    if forward:
        args.append("--ctl-forward")
    r = subprocess.run(args, capture_output=True, cwd=d, check=False, timeout=40)
    (d / "report.json").write_bytes(r.stdout)
    obj = json.loads(r.stdout)
    reaches = type(expect) is bool
    if (
        obj.get("ctl_static_domain", False) is not static
        or obj["ctl_forward"] is not forward
    ):
        raise ValueError("flags")
    if reaches:
        if not (
            r.returncode == 0
            and obj["formula_value"] is expect
            and obj["total"] is True
            and obj["query_seconds"] is not None
        ):
            raise ValueError(case_id)
    elif not (
        r.returncode != 0
        and obj["formula_value"] is None
        and obj["status"] == expect
        and obj["query_seconds"] is None
    ):
        raise ValueError(case_id)
    text = (d / "out.log").read_text()
    if (
        "-ctt domain.smv" not in text
        or ("-dynamic -df -dcx -ctt domain.smv" in text) is static
        or ("--- decision ---" in text) is not reaches
    ):
        raise ValueError(case_id)


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve(strict=True)
    base = Path(__file__).resolve().parents[3] / "outputs"
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="precheck-", dir=base))
    for stat, fwd in product((False, True), repeat=2):
        for guard, expected in [
            ("TRANS TRUE", False),
            ("TRANS !next(z)", True),
            ("INIT FALSE", "empty-initial-domain"),
            ("TRANS FALSE", "non-total-model"),
        ]:
            check(root, binary, guard, expected, stat, fwd)
    print("16 controls OK", root)
