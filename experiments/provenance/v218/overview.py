"""Verify and display the main claims using tracked observations, offline."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
ROOT = V.parents[1]


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(name):
    def check(fields):
        obj = dict(fields)
        require(len(obj) == len(fields), name)
        return obj

    return json.loads((V / name).read_bytes(), object_pairs_hook=check)


def recount():
    checks = [
        "v190/recount",
        "v191/recount",
        "v193/characterize",
        "v199/compare",
        "v200/compare",
        "v201/reconcile",
        "v203/compare203",
        "v203/audit203",
        "v205/recount",
        "v207/score207",
        "v207/audit207",
        "v208/recount",
        "v210/validate",
        "v211/contrast",
        "v211/bound",
        "v211/scan211",
        "v213/recount",
        "v215/combine",
        "v217/results",
        "v218/compare",
        "v219/recount",
        "v220/recount",
    ]
    for check in checks:
        subprocess.run(
            [sys.executable, "-B", V / (check + ".py")],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            check=True,
        )
    return len(checks)


def main():
    n = recount()
    proof = read("v215/linux.json")["proofs"]
    old = read("v212/rows.json") | read("v213/rows.json")
    new = read("v219/results.json")
    require(
        len(proof) == len(old) == 28 and len(new) == 8 and old.keys() == proof.keys(),
        "panel",
    )
    answers = {}
    for k, r in old.items():
        require(
            r["support"]["status"] == "ok"
            and proof[k]["queries"] == r["probes"]["queries"],
            "model",
        )
        candidates = set()
        if r["coi"]["status"] == "ok":
            candidates.add(r["coi"]["answers"][1])
        if k in new:
            require(new[k]["original"] == proof[k]["queries"], "same original")
            if new[k]["coi"]["status"] == "ok":
                candidates.add(new[k]["coi"]["answers"][0])
        require(candidates == {proof[k]["answers"][1]}, k)
        answers[k] = candidates.pop()
    b = Counter()
    for label in ["3", "4"]:
        b.update(read("v203/results.json")[label]["metrics"]["one_line"])
    control = read("v211/results.json")
    scan = read("v211/alerts.json")
    seen = read("v211/observations.json")
    pairs = []
    for name in sorted(
        k for k in seen if k[3:5] == "0-" and k[:2] in {"NN", "NC", "CN", "CC"}
    ):
        peer = name[:3] + "1" + name[4:]
        pairs.append(
            tuple(seen[k]["free"]["answers"]["received"] for k in [name, peer])
        )
    require(len(pairs) == scan["scored"] == scan["same"] == 24, "one line")
    fwd = pairs.count((False, True))
    rev = pairs.count((True, False))
    require(
        fwd + rev
        == scan["receipt_change_same_alerts"]
        == len(control["receipt_change"]),
        "direction",
    )
    observed = read("v165/stages.json")["stages"]
    panel = read("v165/summary.json")
    require(
        not panel["mismatch"]
        and not panel["unknown"]
        and sum(observed.values()) == 797,
        "baseline",
    )
    eligible = sum(v for k, v in observed.items() if k.startswith("11"))
    hits = sum(v for k, v in observed.items() if k.startswith("111"))
    print(
        f"保存済み記録を{n}本のスクリプトで照合．この集計ではモデル検査を再実行していない．"
    )
    print(
        f"1. 従来のArtifact {sum(observed.values())}条件中，保存可能{eligible}，復元可能{hits}，保存できても復元不達{eligible - hits}．"
    )
    print(
        f"2. 補助の改名{len(pairs)}組で指摘は全て同じ．不達から復元可{fwd}組，逆{rev}組．"
    )
    print(
        f"3. 世代の比較{b['pairs']}組中，復元の可否が変化{b['p2']}組，うち指摘が同じ{b['p2_same_alerts']}組．"
    )
    print(
        f"4. 並列{len(old)}対で8問のBDDが完了したのは{sum(any(r[m]['status'] == 'ok' for m in ['all', 'coi']) for r in old.values())}対．復元単独の追試を含めると，復元可{sum(answers.values())}，不達{len(answers) - sum(answers.values())}．"
    )
    stats = Counter(r["status"] for r in read("v220/results.json").values())
    stats.update(new[k]["coi"]["status"] for k in new if k.startswith("31-"))
    require(sum(stats.values()) == 16, "size")
    print(
        f"5. 32jobの2対で8式を別々に判定．完了{stats['ok']}，時間切れ{stats['timeout']}．専用証明は別集計．"
    )


if __name__ == "__main__":
    main()
