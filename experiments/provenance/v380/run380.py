"""Use the same checked, chunked runner as the direct-only study with a different scenario."""

import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v375"))
import run375
from ancestor380 import HERE, TOOLS, files, forecast, need


def frozen():
    summary, rows = forecast()
    need(
        summary == run375.read((HERE / "expected.json").read_bytes())
        and summary["digest"]
        == "a7b96fcd38a0c5914208364165043c712bd3415e97af5eb0ac60384ea8d9c180",
        "registration",
    )
    return summary, rows


if __name__ == "__main__":
    if len(sys.argv) == 1:
        summary, rows = frozen()
        data = run375.read(gzip.decompress((HERE / "results.json.gz").read_bytes()))
        run375.check(data, rows, rows, summary, True, tools=TOOLS)
    else:
        run375.main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
            registry=frozen,
            tools=TOOLS,
            source=files,
        )
