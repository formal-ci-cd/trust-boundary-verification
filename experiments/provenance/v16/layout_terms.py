"""File-level and object-level observations for an identical source and destination."""

from pathlib import Path

from scan import require


def questions(m):
    roots = {(x["job"], x["path"]) for x in m["upload_file_roots"]}
    typed = {
        o["id"]: Path(o["path"]).name
        for o in m["objects"]
        if not o["cache"]
        and (o["job"], o["path"]) in roots
        and o["patterns"] == [o["path"]]
    }
    members = {(a["object"], a["relative_path"]): a for a in m["members"]}
    protection = []
    pairs = []
    flags = []
    for r in m.get("object_receipts", []):
        obj = r["object"]
        if obj not in typed:
            continue
        member = members[obj, typed[obj]]
        child = r["destination"].rstrip("/") + "/" + typed[obj]
        [rec] = [
            c
            for c in m["member_receipts"]
            if all(c[k] == r[k] for k in ("job", "step", "object"))
            and c["relative_path"] == typed[obj]
            and c["destination"] == child
        ]
        require(member["source_file"], "no source")
        protection.append(f"({obj} & !{member['presence']})")
        pairs.append(f"({r['received']} xor {rec['received']})")
        flags.append(rec["received"])
    if not pairs:
        return None, []
    return ("(" + " | ".join(sorted(set(protection + pairs))) + ")", sorted(set(flags)))
