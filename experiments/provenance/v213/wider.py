"""Extend the same experiment to the default job limit after the first panel."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v212"))
from measure212 import main, plan

PIN = "2ad8f4b65c0906729444ae57782f9ffc0e63c7ba6ae3b33a86a3041547ac0264"


def larger():
    return plan((12, 14, 16, 20, 24, 28, 31))


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        False,
        registry=larger,
        pin=PIN,
    )
