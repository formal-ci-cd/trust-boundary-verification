"""Archive the ten existing trials in a fresh directory without running NuSMV."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v359"), str(V / "v357")]
from add359 import verify
from recount357 import check_rows, gather, read


def collect(src, dest):
    data = read((src / "results.json").read_bytes())
    verify(data)
    graphs = {k: read((src / k / "encoded.json").read_bytes()) for k in data["rows"]}
    check_rows(data["rows"], graphs)
    dest.mkdir()
    gather(dest, data, graphs)


if __name__ == "__main__":
    collect(Path(sys.argv[1]), Path(sys.argv[2]))
