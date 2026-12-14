"""Register the finite question grid independently of compiler output."""
import itertools
import json
import sys
from pathlib import Path


def grid():
    rows = {}
    for case,policy,outcome,version in itertools.product(
            ("59","66"),("historical","current"),("success","free"),("equal","different")):
        name = "-".join((case,policy,outcome,version))
        connected = case=="59" and policy=="historical" and version=="equal"
        rows[name]=dict(case=case,policy=policy,outcome=outcome,version=version,
                        expected=dict(both_active=True,saved_active=not(case=="59" and policy=="current"),
                                      picked=connected,read_with_contents=connected))
    return rows


if __name__=="__main__":
    with Path(sys.argv[1]).open("x") as f:
        json.dump(grid(),f,indent=2)
        f.write("\n")
