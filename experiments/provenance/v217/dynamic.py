"""Apply both dynamic modes to the exact same inputs and initial order."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v216"))
from timing import main

if __name__ == "__main__":
    main(
        *map(Path, sys.argv[1:4]),
        int(sys.argv[4]),
        "--audit" in sys.argv,
        False,
        modes=("dynamic", "dynamic_coi"),
    )
