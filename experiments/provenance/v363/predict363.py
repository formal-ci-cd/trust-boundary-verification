"""Send only two raw texts to each fresh process. No expected labels are loaded."""

import json
import subprocess

from pack363 import HERE, encode, need, pairs, sha


def predict():
    table = {}
    for pair in pairs():
        raw = encode(pair)
        proc = subprocess.run(
            ["ruby", "--disable-gems", "graph363.rb"],
            cwd=HERE,
            check=True,
            input=raw,
            stdout=subprocess.PIPE,
            timeout=20,
        )
        key = sha(raw)
        need(key not in table, "duplicate pair")
        table[key] = json.loads(proc.stdout)
    need(len(table) == 64, "panel")
    return table


if __name__ == "__main__":
    print(json.dumps(predict(), sort_keys=True, indent=2))
