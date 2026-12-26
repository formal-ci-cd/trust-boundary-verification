"""Archive only executed bit vectors by index and independently rejoin the historic model hashes."""

import gzip
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v409"))
from check409 import graph_table, membership, originals
from direct425 import D, check, ids, need, plan, read, template


def main(folder):
    labels, _, keys, known = membership("full")
    ref = originals()
    extra = graph_table(labels)
    seen = set()
    counts = Counter()
    reach = Counter()
    for phase in ("pilot", "rest"):
        info = read((D / (phase + ".json")).read_bytes())
        check(info, phase)
        group = ids(phase)
        p = D / (phase + ".json.gz")
        if folder:
            h = sha256()
            with (
                gzip.open(folder / (phase + ".jsonl.gz")) as stream,
                p.open("xb") as output,
                gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as dst,
            ):
                for line in stream:
                    h.update(line)
                    index, _, bits, *_ = read(line)
                    dst.write(template.encode([index, bits]))
            need(h.hexdigest() == info["all_fields"], "execution ledger")
        stamp = sha256()
        with gzip.open(p) as stream:
            for line, (i, k, flag) in zip(stream, group, strict=True):
                idx, obs = read(line)
                need(
                    idx == i
                    and keys[i][:2] == (k, flag)
                    and len(obs) == 20
                    and set(obs) <= {"0", "1"},
                    "entry",
                )
                prior = (
                    ref["ancestors" if flag else "direct"][k]
                    if k in known
                    else extra[k]
                )
                raw = prior[1]

                def bit(n, prior=prior):
                    return prior[0][labels.index(n)] == "1"

                saved = obs[0] == "1"
                gain = obs[1] == "1"
                need(
                    saved
                    == bit("no_pr_object_available")
                    == bit("no_pr_object_restored")
                    == bit("j4_done")
                    and gain == bit("no_pr_artifact_boundary")
                    and not bit("j4_failed"),
                    "publish",
                )
                need(saved or bit("j4_skipped"), "non-vacuity")
                reach["gain" if gain else "plain" if saved else "not_saved"] += 1
                reach["sometimes_skipped"] += saved and bit("j4_skipped")
                need(raw not in seen, "duplicate")
                seen.add(raw)
                stamp.update(template.encode([idx, raw, obs]))
                counts.update({j: int(bit) for j, bit in enumerate(obs)})
        need(stamp.hexdigest() == info["comparison"]["sha"], "per-model answers")
    need(len(seen) == plan()["models"], "inventory")
    print(len(seen), [counts[i] for i in range(20)], dict(reach))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) == 2 else None)
